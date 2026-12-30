# Leak XIV — assembly verifier (certification gate) on Tengai v4.37.1 + OCaml WARRANT.
#
# Repurposed from Mathlib v4.32.0 onto `competemath/tengai` (`leanprover/lean4:v4.37.1`)
# with dual independent certification:
#   1. Lean 4 v4.37.1 warm `Tengai` + `TengaiSolver` kernel compilation + `#print axioms` gate,
#   2. `tengai-audit` (`trustLevel := 0`) + `lean4export` + OCaml `WARRANT`
#      (`competemath/warrant` @ `82ae0cf9ef`, `--allow-axioms` restricted to
#      `{propext, Classical.choice, Quot.sound}`).
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    ELAN_HOME=/opt/elan \
    OPAMROOT=/opt/opam \
    PATH=/opt/elan/bin:/opt/opam/5.3.0/bin:$PATH

RUN apt-get update && apt-get install -y --no-install-recommends \
      curl git ca-certificates python3 python3-pip python3-venv \
      build-essential unzip zstd opam bubblewrap m4 pkg-config \
    && rm -rf /var/lib/apt/lists/*

ARG TOOLCHAIN=leanprover/lean4:v4.37.1
ARG WARRANT_REV=82ae0cf9ef9b69c9593f41317562badf52bb2832

RUN curl -fsSL https://elan.lean-lang.org/elan-init.sh -o /tmp/elan-init.sh \
    && sh /tmp/elan-init.sh -y --default-toolchain ${TOOLCHAIN} \
    && rm /tmp/elan-init.sh \
    && lean --version

COPY gateway/ /opt/gateway/
WORKDIR /opt/gateway
RUN lake update && lake build \
    && cd .lake/packages/Tengai && lake build tengai-audit

RUN git clone --depth 50 https://github.com/leanprover-community/repl /opt/repl \
    && cd /opt/repl \
    && (git checkout v4.37.1 2>/dev/null || (echo "${TOOLCHAIN}" > lean-toolchain && lake update)) \
    && lake build \
    && test -x .lake/build/bin/repl

RUN git clone --depth 50 https://github.com/leanprover/lean4export /opt/lean4export \
    && cd /opt/lean4export \
    && echo "${TOOLCHAIN}" > lean-toolchain \
    && lake build \
    && test -x .lake/build/bin/lean4export

RUN opam init --disable-sandboxing -y --bare \
    && opam switch create 5.3.0 5.3.0 -y \
    && git clone https://github.com/competemath/warrant /opt/warrant \
    && cd /opt/warrant \
    && git checkout ${WARRANT_REV} \
    && opam install . --deps-only -y --switch=5.3.0 \
    && opam exec --switch=5.3.0 -- dune build \
    && test -x _build/default/bin/main.exe

RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir \
      fastmcp nest_asyncio "uvicorn[standard]"
ENV PATH=/opt/venv/bin:$PATH

COPY shared/ /opt/shared/
COPY server.py /opt/leak-xiv/server.py

ENV POOL_SIZE=1 \
    LAZY=0 \
    GATEWAY_DIR=/opt/gateway \
    REPL_IMPORTS="import Tengai\nimport TengaiSolver" \
    LEAN4EXPORT_BIN=/opt/lean4export/.lake/build/bin/lean4export \
    WARRANT_BIN=/opt/warrant/_build/default/bin/main.exe \
    TENGAI_AUDIT_BIN=/opt/gateway/.lake/packages/Tengai/.lake/build/bin/tengai-audit \
    SHARED_DIR=/opt/shared

WORKDIR /opt/leak-xiv
EXPOSE 7860
CMD ["python3", "server.py"]
