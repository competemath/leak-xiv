"""Unit tests for Leak XIV (Tengai v4.37.1 + OCaml WARRANT assembly certification gate)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared"))
import blueprint as bp  # noqa: E402
import repl_pool as rp  # noqa: E402


class LeakXIVTests(unittest.TestCase):
    def test_gateway_and_dockerfile_pin_tengai_v437_and_ocaml_warrant(self):
        tc = (ROOT / "gateway" / "lean-toolchain").read_text(encoding="utf-8").strip()
        self.assertEqual(tc, "leanprover/lean4:v4.37.1")
        df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("https://github.com/competemath/warrant", df)
        self.assertIn("82ae0cf9ef9b69c9593f41317562badf52bb2832", df)
        srv = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn("allowed_axioms.json", srv)
        self.assertIn("json.dumps(list(AXIOM_ALLOWED))", srv)

    def test_resolve_effective_imports_and_safeguards(self):
        merged = rp.resolve_effective_imports("import Tengai\\nimport TengaiSolver", "TengaiData.Topic.Physics")
        self.assertEqual(
            merged.splitlines(),
            ["import Tengai", "import TengaiSolver", "import TengaiData.Topic.Physics"],
        )
        with self.assertRaises(ValueError):
            rp.resolve_effective_imports("import Tengai", "Tengai\n#eval IO.println 1")
        phys = rp.resolve_effective_imports(
            "import Tengai\\nimport TengaiSolver",
            "TengaiData.Topic.AnalysisInequalities",
            mode="physics",
        )
        self.assertEqual(
            phys.splitlines(),
            [
                "import Tengai.Modes.Physics",
                "import TengaiSolver",
                "import TengaiData.Topic.AnalysisInequalities",
            ],
        )
        self.assertNotEqual(bp.forbidden_violations("axiom hole : 1 = 2"), [])


if __name__ == "__main__":
    unittest.main()
