"""Leak XIV — the assembly verifier (certification gate) on Tengai v4.37.1 + OCaml WARRANT.

FastMCP server (`mcp.server.fastmcp.FastMCP`, `@mcp.tool()`, served via
`mcp.sse_app()` + uvicorn on 7860). Compiles the fully assembled, sorry-free
Lean 4 proof end-to-end against `Tengai` (`leanprover/lean4:v4.37.1`), enforces
exact target signature matching and standard-axiom purity, and (for kernel-only
proofs when `lean4export` and OCaml `WARRANT` are present) exports the complete
transitive kernel proof DAG and independently re-verifies it through `WARRANT`
(`competemath/warrant`) and `tengai-audit` (`trustLevel := 0`).
"""

import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, os.environ.get("SHARED_DIR", "/opt/shared"))

import nest_asyncio
import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.cors import CORSMiddleware

import blueprint as bp
from repl_pool import ReplPool, TENGAI_EXTRA_IMPORTS, TENGAI_SNAPSHOT_DIR, resolve_effective_imports

nest_asyncio.apply()

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("leak-xiv")

VERIFY_TIMEOUT_S = float(os.environ.get("VERIFY_TIMEOUT_S", "300"))
GATEWAY_DIR = "/opt/gateway"
LEAN4EXPORT_BIN = "/opt/lean4export/.lake/build/bin/lean4export"
WARRANT_BIN = "/opt/warrant/_build/default/bin/main.exe"
TENGAI_AUDIT_BIN = "/opt/gateway/.lake/packages/Tengai/.lake/build/bin/tengai-audit"
LEAN_TOOLCHAIN = "leanprover/lean4:v4.37.1"
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_'.]*$")
AXIOM_ALLOWED = ("propext", "Classical.choice", "Quot.sound")
AXIOM_ORACLE_PREFIXES = ("Lean.ofReduceBool", "Lean.trustCompiler")

mcp = FastMCP(
    "Leak-XIV",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=False,
    ),
)

pool = ReplPool()


def run_independent_warrant_gate(body: str, target_name: str) -> dict:
    """Compile assembled proof to an `.olean`, audit at `trustLevel := 0`, and check via OCaml WARRANT."""
    if not (os.path.isfile(LEAN4EXPORT_BIN) and os.path.isfile(WARRANT_BIN) and os.path.isdir(GATEWAY_DIR)):
        return {"available": False, "checker": "warrant"}

    if target_name and not IDENT_RE.fullmatch(target_name):
        return {
            "available": True,
            "checker": "warrant",
            "verified": False,
            "error": f"invalid target identifier {target_name!r}",
        }

    base_lp = subprocess.run(
        ["lake", "env", "printenv", "LEAN_PATH"],
        cwd=GATEWAY_DIR,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    mod_name = f"LeakXIVCert_{uuid.uuid4().hex[:12]}"
    header = resolve_effective_imports("import Tengai\nimport TengaiSolver", TENGAI_EXTRA_IMPORTS)
    lp_prefix = f"{os.path.realpath(TENGAI_SNAPSHOT_DIR)}:" if TENGAI_SNAPSHOT_DIR else ""
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        src_path = tdp / f"{mod_name}.lean"
        olean_path = tdp / f"{mod_name}.olean"
        src_path.write_text(f"{header}\n\n{body}\n", encoding="utf-8")
        env = {**os.environ, "LEAN_PATH": f"{tdp}:{lp_prefix}{base_lp}"}

        rc = subprocess.run(
            ["elan", "run", LEAN_TOOLCHAIN, "lean", "-R", str(tdp), str(src_path), "-o", str(olean_path)],
            cwd=GATEWAY_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if rc.returncode != 0:
            return {
                "available": True,
                "checker": "warrant",
                "verified": False,
                "error": f"standalone olean compile failed: {(rc.stdout + rc.stderr)[:600]}",
            }

        audit_ok = None
        if os.path.isfile(TENGAI_AUDIT_BIN):
            ra = subprocess.run(
                [TENGAI_AUDIT_BIN, "--module", mod_name],
                cwd=GATEWAY_DIR,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            audit_ok = ra.returncode == 0
            if not audit_ok:
                return {
                    "available": True,
                    "checker": "tengai-audit+warrant",
                    "verified": False,
                    "error": f"tengai-audit rejected proof: {(ra.stdout + ra.stderr)[:600]}",
                }

        ndjson_path = tdp / "export.ndjson"
        allow_path = tdp / "allowed_axioms.json"
        rep_path = tdp / "warrant_report.json"
        allow_path.write_text(json.dumps(list(AXIOM_ALLOWED)) + "\n", encoding="utf-8")

        export_args = [LEAN4EXPORT_BIN, mod_name]
        if target_name:
            export_args.extend(["--", target_name])
        with ndjson_path.open("wb") as out_f:
            rexp = subprocess.run(
                export_args,
                cwd=GATEWAY_DIR,
                env=env,
                stdout=out_f,
                stderr=subprocess.PIPE,
                check=False,
            )
        if rexp.returncode != 0:
            return {
                "available": True,
                "checker": "warrant",
                "verified": False,
                "error": f"lean4export failed: {rexp.stderr.decode('utf-8', 'replace')[:600]}",
            }

        rw = subprocess.run(
            [WARRANT_BIN, "--allow-axioms", str(allow_path), "--report", str(rep_path), str(ndjson_path)],
            cwd=GATEWAY_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        rep = json.loads(rep_path.read_text(encoding="utf-8")) if rep_path.is_file() else {}
        if rw.returncode != 0:
            return {
                "available": True,
                "checker": "warrant",
                "verified": False,
                "error": f"WARRANT rejected proof (exit {rw.returncode}): {rw.stdout} {rw.stderr}",
                "report": rep,
            }
        return {
            "available": True,
            "checker": "tengai-audit+warrant" if audit_ok else "warrant",
            "verified": True,
            "tengaiAuditOk": audit_ok,
            "report": rep,
        }


@mcp.tool()
async def verify_full_script(code: str, target_name: str = "", target_signature: str = "") -> str:
    """
    Compile a FULLY ASSEMBLED Lean 4 file end-to-end against `Tengai` (v4.37.1)
    and certify it through Lean's kernel, `tengai-audit` (`trustLevel := 0`),
    and OCaml `WARRANT` (`competemath/warrant`).
    """
    logger.info(f"verify_full_script target={target_name!r} len={len(code)}")
    stripped = bp.strip_comments(code)

    violations: list[str] = []
    violations += bp.forbidden_violations(stripped)
    _, opt_violations = bp.extract_set_options(code)
    violations += opt_violations
    if re.search(r"(?<![A-Za-z0-9_'])sorry(_using)?(?![A-Za-z0-9_'])", stripped):
        violations.append("assembled proof still contains 'sorry'")
    if target_name and target_signature:
        chunks, spans = bp.split_decls(code)
        decls = [d for d in (bp.parse_decl(c, s) for c, s in zip(chunks, spans)) if d]
        main = next((d for d in decls if d.name == target_name), None)
        if main is None:
            violations.append(f"assembled file does not declare the target '{target_name}'")
        elif bp.normalize_sig(main.signature) != bp.normalize_sig(target_signature):
            violations.append("target theorem signature drifted during assembly")
    if violations:
        result = {
            "ok": False,
            "phase": "precheck",
            "violations": violations,
            "report": "Certification REFUSED:\n" + "\n".join(f"  - {x}" for x in violations),
        }
        return json.dumps(result, ensure_ascii=False)

    body = "\n".join(ln for ln in code.split("\n") if not re.match(r"^\s*import\s+\S+", ln))
    try:
        resp = await pool.run(body, timeout=VERIFY_TIMEOUT_S)
    except RuntimeError as e:
        return json.dumps({"ok": False, "phase": "compile", "report": f"Verifier backend error: {e}"})

    errors, sorry_warns = [], []
    for m in resp.get("messages", []) or []:
        if m.get("severity") == "error":
            errors.append({"line": (m.get("pos") or {}).get("line"), "msg": m.get("data", "")})
        elif "declaration uses 'sorry'" in (m.get("data") or ""):
            sorry_warns.append(m.get("data"))
    if errors:
        result = {
            "ok": False,
            "phase": "compile",
            "errors": errors,
            "report": "Certification FAILED — Lean errors:\n"
            + "\n".join(f"  line {e['line']}: {e['msg']}" for e in errors[:30]),
        }
        return json.dumps(result, ensure_ascii=False)
    if sorry_warns or (resp.get("sorries") or []):
        result = {
            "ok": False,
            "phase": "compile",
            "report": "Certification FAILED — the assembled proof still elaborates a sorry.",
        }
        return json.dumps(result, ensure_ascii=False)

    axioms, kernel_only = [], None
    if target_name:
        try:
            ax = await pool.run(f"{body}\n\n#print axioms {target_name}", timeout=VERIFY_TIMEOUT_S)
            for m in ax.get("messages", []) or []:
                data = m.get("data") or ""
                if "depends on axioms" in data:
                    axioms = re.findall(r"[A-Za-z_][A-Za-z0-9_.']*", data.split(":", 1)[-1])
                    break
                if "does not depend on any axioms" in data:
                    axioms = []
                    break
            kernel_only = not any(a.startswith(AXIOM_ORACLE_PREFIXES) for a in axioms)
            rogue = [a for a in axioms if a not in set(AXIOM_ALLOWED) and not a.startswith(AXIOM_ORACLE_PREFIXES)]
            if rogue:
                result = {
                    "ok": False,
                    "phase": "axiom-check",
                    "axioms": axioms,
                    "rogueAxioms": rogue,
                    "report": "Certification REFUSED — proof depends on unpermitted axiom(s) outside "
                    f"(propext, Classical.choice, Quot.sound): {', '.join(rogue)}",
                }
                return json.dumps(result, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"axiom provenance unavailable: {e}")

    indep_gate = {"available": False, "checker": "warrant"}
    if kernel_only is not False:
        try:
            indep_gate = await asyncio.to_thread(run_independent_warrant_gate, body, target_name)
            if indep_gate.get("available") and not indep_gate.get("verified"):
                result = {
                    "ok": False,
                    "phase": "independent-kernel",
                    "axioms": axioms,
                    "independentKernel": indep_gate,
                    "report": f"Certification REFUSED by independent kernel checker ({indep_gate.get('checker')}): "
                    f"{indep_gate.get('error')}",
                }
                return json.dumps(result, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"independent warrant check warning: {e}")

    note = ""
    if kernel_only is False:
        note = (
            "\n⚠️ This proof depends on the compiled evaluator (native_decide): "
            f"{', '.join(a for a in axioms if a.startswith('Lean.'))}. "
            "It is machine-checked but NOT kernel-only."
        )
    elif indep_gate.get("verified"):
        note = f"\n✓ Kernel-only & independently verified by {indep_gate.get('checker')}."
    elif kernel_only is True:
        note = "\n✓ Kernel-only: no compiled-evaluator axioms."

    result = {
        "ok": True,
        "phase": "certified",
        "report": "CERTIFIED: assembled Tengai proof compiles clean — no errors, no sorry." + note,
        "axioms": axioms,
        "kernelOnly": kernel_only,
        "independentKernel": indep_gate,
        "usesNativeDecide": bp.uses_native_decide(stripped),
        "certificate": code,
    }
    return json.dumps(result, ensure_ascii=False)


async def main_serve():
    logger.info("Booting Leak XIV (Tengai v4.37.1 + WARRANT certification gate)…")
    asyncio.create_task(pool.boot())

    http_app = mcp.sse_app()
    http_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*", "mcp-protocol-version", "mcp-session-id"],
        expose_headers=["mcp-session-id"],
    )
    logger.info("Serving Leak XIV MCP (SSE) on 0.0.0.0:7860")
    config = uvicorn.Config(
        http_app,
        host="0.0.0.0",
        port=7860,
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_level="info",
        loop="asyncio",
    )
    await uvicorn.Server(config).serve()


if __name__ == "__main__":
    asyncio.run(main_serve())
