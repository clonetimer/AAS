# P1-C R4.11 — Bounded model selection over evidence-grounded candidates

Status: experimental, behind the existing document workflow. It does not promote an LLM proposal to a diagnosis or executable plan.

## Motivation

R4.9 showed that free-form hypothesis generation by Qwen2.5-1.5B Q4_K_M was not semantically reliable, even when retrieval and schema pruning reduced token counts. R4.10 therefore moved candidate generation to a conservative local evidence-first parser. This creates a safer role for an LLM: resolve residual goal-to-candidate ambiguity without inventing mechanism structure.

## Selector contract

- Input is recomputed from the authorized document and operator-confirmed channel metadata using the R4.10 evidence-first parser.
- The model sees only the detection goal and a compact candidate menu: candidate ID, reviewed family, exact driver/response channel IDs and names, units, scope, support status, and at most two short source-bound evidence excerpts.
- JSON Schema exposes only one field: `selected_candidate_ids`, enumerated from the validated candidate pool. A non-empty array selects existing IDs; an empty array is abstention. AAS maps abstention to a local bounded clarification code, so the model does not spend output tokens generating questions.
- The model cannot add candidates, change channel direction, alter scope, fabricate evidence, or nominate a solver.
- Output budget is 64 tokens; one generation call maximum; no retry. Provider usage is retained. If generation fails before usage is returned, token counts are null, not zero.
- A deterministic goal-family match bypasses the model. A unique candidate is selected locally only when the goal also names its family or channel. If there is no model configuration or cloud consent, the result remains NEEDS_OPERATOR_SELECTION.
- The selected subset is passed to the same deterministic advisory DAG compiler. Every task remains operator-reviewed and non-executable.

## Token policy

- Explicit goal/family matches: zero model calls.
- Residual ambiguity among source-grounded candidates: at most one 64-output-token call.
- The selector does not receive the full document or telemetry.
- No token-saving percentage is claimed until a live paired selector benchmark reports provider usage over a frozen cohort.

## Tests

The R4.10 evidence-first test module now includes:
- local goal-family selection without a model call;
- one-call selection constrained to enumerated candidate IDs;
- result cache and zero current usage on a cache hit;
- rejection of fabricated IDs with attempted-call accounting;
- empty-array abstention and local clarification mapping;
- cloud-consent enforcement.

The browser acceptance additionally exercises the selector route using a labelled synthetic Ollama fixture. This validates API/UI wiring, not live model quality. A real-model selector comparison remains pending.

## Frozen real-model evaluation

- Added `tests/p1c_r411_selector_cases.json`: eight authored synthetic cases, each with two source-grounded candidate mechanisms. Five require selecting one or more candidates; three require clarification rather than a guess.
- Candidate-pool gold is separate from selected-set gold. Preflight verifies the local extractor against the complete candidate pool before any model call. Gold is never passed to the selector.
- `scripts/benchmark_p1c_r411_selector.py` reports candidate-pool exactness, selection exactness, precision/recall, correct abstention, false selections, model calls, provider-reported input/output tokens, latency and unknown-usage cases.
- `.github/workflows/p1c-r411-selector-real-model.yml` runs the frozen cohort with local Qwen2.5-1.5B, no cloud fallback and no retries. Real-model results are pending; no selector accuracy or token-saving percentage is claimed yet.

## Limits

This is candidate relevance selection, not physical causal inference. A correct selector cannot repair a bad local candidate extractor. Candidate extraction remains narrow, template-based and conservative. Human review, independent expert adjudication and real-device validation are still required.
