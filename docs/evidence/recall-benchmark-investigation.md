# Recall@5 “97.3%” investigation

**Date:** 2026-12-10  
**Scope:** Repository history, evaluation artifacts, and public documentation.

## Question

Whether a hybrid retrieval Recall@5 of **97.3%** was ever measured and supports a public claim.

## Methods

1. Full-text search of the working tree for `97.3`, `0.973`, and `973` in evaluation contexts.
2. `git log --all -S "97.3"` and `-S "0.973"` across all branches and tags.
3. Review of committed evaluation JSON under `evaluation/` and RAG reports in `docs/assistant-rag-evaluation.md`.

## Findings

| Search | Result |
|--------|--------|
| Working tree `97.3` | Single hit: `latency_ms: 97.37` in `evaluation/phase2a/results/deterministic-integrated-baseline.json` (milliseconds, not recall). |
| Working tree `0.973` | No recall metric. |
| Git history `-S "97.3"` | Commit `e836a0a9` (*feat(evaluation): add integrated phase2a baseline*) touches Phase 2A integrated baseline; diff does not introduce a 97.3% Recall@5 figure. |
| Documented hybrid/recall figures | Plover Dock **0.9286**; Orry Beacon **0.8056**; connected Ollama development **0.9615**; Feld development hybrid candidates **1.0** (narrow dev set); fresh ingestion probe **0.75** (below 0.90 target). |

## Conclusion

**No reproducible evidence** in this repository supports a published **97.3% hybrid Recall@5** benchmark. The figure is likely a misremembered statistic (for example **92.86%** Plover Dock, **96.15%** connected development, or **97.37 ms** latency).

## Public documentation policy

Public-facing materials must use only verified metrics with dataset and configuration caveats (see `docs/SHOWCASE.md` and `apps/web-rebuild/src/app/case-study/page.tsx`).