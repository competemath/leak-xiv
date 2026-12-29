<p align="center"><img src="logo.png" alt="Leak" width="180"></p>

---
title: Leak XIV
emoji: 🏁
colorFrom: green
colorTo: yellow
sdk: docker
pinned: false
short_description: Tengai v4.37.1 + tengai-audit + OCaml WARRANT certification gate
---

# Leak XIV — Assembly Verifier on Tengai @ v4.37.1 + OCaml WARRANT

The final zero-trust certification gate for the Goedel-Architect pipeline,
repurposed from Mathlib `v4.32.0` onto **[Tengai](https://github.com/competemath/tengai)**
(`leanprover/lean4:v4.37.1`) with dual independent kernel checking:

1. **Lean 4 `v4.37.1` Kernel + Axiom Closure Gate**: verifies exact target theorem signature, zero `sorry`, and zero unpermitted axioms outside `{propext, Classical.choice, Quot.sound}`.
2. **`tengai-audit` (`trustLevel := 0`) + OCaml [WARRANT](https://github.com/competemath/warrant) (`82ae0cf9ef`)**: exports the complete transitive kernel proof DAG via `lean4export` and independently typechecks every constant in OCaml `WARRANT`.
