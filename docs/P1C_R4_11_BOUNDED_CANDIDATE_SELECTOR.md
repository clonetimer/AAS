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
- The paired local-Qwen benchmark measured 2,276 total tokens with the original three-field response and 2,092 with the ID-only response (-8.1% total; -55.2% output tokens). This is a cost reduction only; semantic quality remains inadequate (see the frozen result below).

## Tests

The R4.10 evidence-first test module now includes:
- local goal-family selection without a model call;
- one-call selection constrained to enumerated candidate IDs;
- result cache and zero current usage on a cache hit;
- rejection of fabricated IDs with attempted-call accounting;
- empty-array abstention and local clarification mapping;
- cloud-consent enforcement.

The browser acceptance additionally exercises the selector route using a labelled synthetic Ollama fixture. This validates API/UI wiring, not live model quality. The real-model comparison is recorded below.

## Frozen real-model evaluation

- Added `tests/p1c_r411_selector_cases.json`: eight authored synthetic cases, each with two source-grounded candidate mechanisms. Five require selecting one or more candidates; three require clarification rather than a guess.
- Candidate-pool gold is separate from selected-set gold. Preflight verifies the local extractor against the complete candidate pool before any model call. Gold is never passed to the selector.
- `scripts/benchmark_p1c_r411_selector.py` reports candidate-pool exactness, selection exactness, precision/recall, correct abstention, false selections, model calls, provider-reported input/output tokens, latency and unknown-usage cases.
- `.github/workflows/p1c-r411-selector-real-model.yml` runs the frozen cohort with local Qwen2.5-1.5B, no cloud fallback and no retries. Real-model results are pending; no selector accuracy or token-saving percentage is claimed yet.

## Real local-model result — 2026-11-29

- Frozen cohort: eight authored synthetic cases, two candidates per case; candidate extraction exactness **8/8**. Gold was not passed to the model.
- Model: local Ollama `qwen2.5:1.5b`, GGUF Q4_K_M, digest `65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b`; no cloud fallback, no retries.
- Original three-field schema, run [46259922493](https://github.com/clonetimer/AAS/actions/runs/46259922493): 0/8 exact selection-or-abstention cases; 2,015 input + 261 output = 2,276 tokens.
- Compact ID-only schema, run [46261976192](https://github.com/clonetimer/AAS/actions/runs/46261976192): 1/8 exact cases (12.5%); precision 0.357, recall 0.833; correct clarification 0/3; 5 TP, 9 FP, 1 FN; 1,975 input + 117 output = 2,092 tokens; median latency 1,640.5 ms.
- The compact schema reduced total tokens by 8.1% and output tokens by 55.2%, but did **not** establish useful semantic selection. The model selected both candidates in six cases that required one selection or abstention, and abstained incorrectly in one positive case. The only exactly correct case was the explicit two-target request.
- Decision: keep R4.11 experimental and do not enable automatic model selection by default. All selected candidates remain advisory and require operator review. This synthetic development cohort is not independent expert evaluation or device validation.

## Next iteration

Prioritize a deterministic, evidence-grounded goal-to-candidate retrieval layer (reviewed channel aliases, mechanism-family cues, and explicit relevance receipts). Use it to resolve clear matches locally and abstain when there is no direct goal anchor. Reserve a model call for residual ambiguity only, and test that path on a separately frozen holdout before considering any larger model.

## Limits

This is candidate relevance selection, not physical causal inference. A correct selector cannot repair a bad local candidate extractor. Candidate extraction remains narrow, template-based and conservative. Human review, independent expert adjudication and real-device validation are still required.
