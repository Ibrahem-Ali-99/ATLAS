# Assistant retrieval and generation

The workspace Assistant answers from one organization's documents and CRM. The retrieval default is `PRODUCTION_PIPELINE = "answerable"` in `apps/api/app/domains/knowledge/retrieval.py`.

Candidate search stays broad. A second stage decides whether a passage actually contains the requested fact. The choice was checked on the Feld development split. The older held-out Feld questions stay a historical benchmark. The fresh Plover Dock set in `app/domains/evaluation/rag_final.py` was scored after the stage was frozen.

## Order of tied passages

Full-text rank is coarse, so different passages often score the same, and a passage's position decides
its fusion score. Ties are ordered: newer document first, then document title and id, then position in
the document. The same database and question therefore return the same passages. Scores, thresholds and
support labels are unchanged.

Limitations:

- The order is a convention, not a relevance judgement. A newer document can displace an older passage
  that answers the question better. The mixed evaluation shows this for M03 and M19 (below).
- Before this order was defined, M03 and M19 passed or failed by chance.
- Re-uploading a document as a new record changes its position in ties. Replacing a document's content
  in place does not.
- Only passage retrieval is covered. The order of CRM records listed in an answer can still differ
  between identical data sets.

## Known retrieval misses in the mixed evaluation

The mixed CRM and document evaluation passes 20 of 24 cases. The other four still run with their
original questions and expected answers, and are listed under `known_misses` in its report.

| Case | Failed checks | Cause |
| --- | --- | --- |
| M03, M19 | answer lacks "Brackley" | The catalogue passage ties with a later-uploaded contract passage and is left out |
| M09 | contract not cited; neither "24 months" nor "90 days" | Documented miss that predates the tie order |
| M16 | neither "USD 15.50" nor "costs" | Documented miss that predates the tie order |

`test_mixed_source_evaluation` fails on a new miss, on a known case failing any different check, on a
known case that does not run, and on an unexpected pass, which needs review before the list changes.
The underlying limitation is that coarse full-text rank leaves ties that no relevance signal settles.
No threshold was tuned and no case is treated specially by the retriever.

## Two stages

1. **Candidates.** The hybrid pool is an AND full-text query, an OR full-text query, and vector neighbors inside the existing cosine cutoff, fused by reciprocal rank `1 / (60 + rank)`. This pool is allowed to include topical neighbors.
2. **Answerability.** `select_answerable` keeps a passage only when the question's rare constraints occur together as positive mentions and the passage has the kind of fact the question asks for: a number, a date, a time, a code, an email, or an address. A negated mention ("is not Feld") does not count. A question joined by "and" plus a following part is searched as separate clauses, and each clause keeps its own current or superseded card. When the question asks for the current fact and both cards are in the pool, the superseded card is dropped. A salary, telephone, mobile, or home-address question is answered only by a passage that states that fact. "No home address is stored" does not answer any of those questions. A clause with no supporting passage is named in the prompt so the model can answer the supported parts and say which part was not found.

The other pipeline names remain callable for comparison: `lexical`, `dense`, `baseline`, `hybrid`, `hybrid_meta`, `hybrid_rerank`, and `hybrid_full`. `search_chunks` still defaults its argument to `hybrid` so older evidence tests keep exercising that path. The Assistant passes `answerable`.

Chunk size stays 800 with overlap 100. The 0.45 and 0.55 distance gates were not moved. A cross-encoder package is not installed, so that comparison was not run. A learned reranker was not added.

## Why dense neighbors are not answers

On local Ollama `nomic-embed-text:v1.5`, development hard negatives landed between cosine distance 0.1973 and 0.3773, inside the 0.45 gate. The Manchester rate question's nearest document was the Feld rate card, because the company name and the words "cold storage" dominate the place name. The home-address question's nearest document was the staff directory, because it names the person. Dense retrieval therefore abstained on none of those questions. The answerability stage abstained on all four.

## Turn order

1. A prompt-injection phrase returns a refusal and does not search.
2. A greeting, general-knowledge question, or writing and reasoning request is answered by the language model. It does not search the workspace, and a greeting does not recite a capability list. A question that already states the quantities for a calculation is arithmetic, even when it mentions a customer or a pallet.
3. A capability question still returns the stored product reply. A request for one record returns one record. A workspace list uses the matching tool. A document question uses the answerable pipeline.
4. A bare topic asks which company or document the member means.
5. Summary, follow-up, appointment, and task turns read one stored lead and, when needed, store a proposal. A delete or other mutation is refused as read-only.
6. A follow-up pronoun is rewritten from the previous user question. The rewrite does not call a model.
7. Document search uses the answerable pipeline. CRM search still adds leads and contacts of a named company.
8. When a specific company fact is not in the records, the reply says it was not found. An explanation with no stored passage may use general knowledge and says it is not a company record.
9. A grounded model call sees only the passages that survived answerability. The prompt tells the model to copy prices, codes, dates, temperatures, units, and opening hours as written, and to copy a code in full. An excerpt that would otherwise end inside a code or a price is extended to the end of that token. The prompt also tells the model to answer every supported part. `attribute_answer` then drops a citation whose text does not contain the number, code, or email in the answer. `80000` and `80,000` are the same figure. `9` and `09` are the same clock component. `19` is not accepted as `9`.

## Public website chat and visitor Assistant sessions

Anonymous website auto-reply and a visitor Assistant session do not call Groq or Ollama unless `ATLAS_PUBLIC_INFERENCE_ENABLED` is true. The default is false, and this work leaves it false.

While the switch is false, a visitor Assistant session keeps the deterministic stand-in. The website widget stores the visitor message and marks the thread for a person.

When the switch is on, both paths call `assess_public_inference` before the model. The Assistant session key is `assistant:{organization_id}:{user_id}`. The widget key is the organization id plus the widget session id. The guard enforces, per API process:

- input length, default 4000 characters
- a minimum gap between messages in one session, default 2 seconds
- a per-session completion budget and a global budget inside a time window
- at most two public generations in flight
- rejection of a prompt-injection phrase, a null byte, a long single-character message, or more than three URLs
- an output-token cap, default 400

The visitor model client uses the deployment's server-side chat settings, not a key stored on the visitor organization. A provider failure is stored as: `Deterministic fallback: the live model did not answer. A person should review this chat. This sentence was not produced by the model.`

Signed-in workspace turns that are not visitor sessions are not counted against the public budget. Visitor embeddings stay on the deterministic embedder.

## Reproduce

```powershell
cd apps/api
uv run pytest tests/test_evidence_answerability.py tests/test_inference_guard.py tests/test_assistant.py -q
$env:ATLAS_LIVE_RAG = "yes"
uv run python -m app.scripts.evaluate_retrieval_experiments
$env:ATLAS_FINAL_EVAL = "yes"
uv run python -m app.scripts.evaluate_final_generation
$env:ATLAS_ACCEPTANCE_EVAL = "yes"
uv run python -m app.scripts.evaluate_acceptance
```

The acceptance command calls Groq through the visitor Assistant. It enables public inference only inside that process. The setting default stays false. Do not set `ATLAS_PUBLIC_INFERENCE_ENABLED` in `.env` for this check.

The measured Orry Beacon results, the remaining misses, and the conversations that stayed factual are in `docs/assistant-rag-evaluation.md`. Retrieval optimization stops at that set. The Assistant is ready for personal product acceptance with those limits recorded.

The live commands send fictional text only. The final command writes Plover rows only inside a transaction on `atlas_test` and rolls them back. Both refuse to run without the environment flags.

## Stage 1.6 integration boundary

The Stage 1.6 qualification exercised this Assistant/RAG boundary as an
integration consumer: typed routing selects the deterministic answerable
pipeline, evidence remains tenant-scoped, investigation reads stored context,
and business mutations become approval proposals before execution. The
qualification added no new retrieval or Assistant algorithm. A bounded private
Groq diagnostic used fictional rubric prompts only; public inference stayed
disabled and Ollama remained available as the local fallback capability.

## Phase 3.2 additions

- **Support check.** After candidate selection the `answerable` and `hybrid_full` pipelines drop
  passages whose IDF-weighted question-term coverage is below `SUPPORT_MIN_COVERAGE` (0.3,
  fitted on the development set; skipped for libraries under 12 chunks). It is lexical, so it
  cannot tell a paraphrase from an absent topic. Similarity is never used as a pass mark.
- **Mixed investigations.** A question with policy vocabulary (policy, requirements, terms,
  SLA, billing, onboarding, contract, procedure, offering, ...) AND a customer in scope
  (named, typed context reference, conversation focus, or "this customer") builds a typed
  `ExecutionPlan` (`mixed_investigation`): `customer_summary`, `list_opportunities(open_only)`,
  and one or two `search_knowledge` steps (the second is the customer's own stored inquiry
  subject for "does the request match our offering"). `assistant/mixed.py` composes the answer
  without a model: stored records, quoted passages, missing information, observations
  (document disagreements, instruction-like passages excluded, question words no passage
  contains) and a rule-based next step. Totals stay per currency. Pure document questions keep
  the established route.
- **Shared definitions.** The Assistant's stalled-opportunity threshold is the workspace's
  Intelligence Center setting (`stalled_opportunity_days`, default 14). The Assistant counts days
  since the opportunity record was updated; the Intelligence Center also counts logged lead
  interactions, so the two lists can differ and the answer says so.
- **Prioritization.** The value signal is relative to other open deals in the same currency;
  nominal amounts are never compared across currencies.
