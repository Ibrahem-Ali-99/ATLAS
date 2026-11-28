# Evaluation

Phase 2A intelligence evaluation is implemented as a pure, database-free
fixture and metric layer. See [the authoritative Phase 2A report](../docs/intelligence-evaluation.md)
and run `python scripts/phase2a_eval.py --out var/phase2a` from the repository
root. The runner uses fictional records, fixed IDs, a fixed seed, and explicit
development, validation, sealed, and adversarial splits. Connected providers
remain budget-gated and public inference remains disabled.
