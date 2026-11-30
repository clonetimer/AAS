# P1-C R4.7 — Retrieval-grounded hypothesis expansion

Status: implementation candidate on the existing P1-C feature branch. This increment does not change the default branch or promote any diagnostic result.

## Why this increment

The P1-C hypothesis expander already uses a family-specific JSON Schema, a 512-token output ceiling, one generation call, evidence-ID validation and result caching. However, the ordinary expand() path still places every mechanism clause into the prompt. The local BM25 document retriever existed, but it was not connected to multi-family hypothesis expansion.

R4.7 connects those two capabilities.

## Runtime path

1. The operator explicitly authorizes processing of a technical document and supplies the equipment, diagnostic goal, time/label/context columns and observable-channel metadata.
2. Local BM25 selects at most three verbatim paragraph windows. No embedding model, extra LLM call or generated summary is used.
3. The full document is scanned locally for scope/limitation clauses. Every such clause is included as a separate source span unless it is already contained in a retrieved window.
4. The model receives only the selected source spans, the declared channels and a family-specific schema. It may return at most three hypotheses and 512 output tokens.
5. AAS validates channel IDs, family assumptions, support status, scope and evidence references. The result is bound to the full document hash and exact source offsets.

If a relevant window is oversized, the scope-clause budget is exceeded, or the prompt exceeds its hard byte budget, the planner abstains. It does not silently clip source text.

## Token accounting

- context_reduction_percent and prompt_byte_savings_percent are byte metrics only. They must not be described as token savings.
- usage.input_tokens and usage.output_tokens are provider-reported usage.
- scripts/benchmark_p1c_document_hypothesis_retrieval.py performs a paired full-context/retrieved-context comparison using the same model, schema and output budget. It performs one call per arm, does not retry and emits no raw document text.
- A token-savings claim remains pending until this benchmark is run against an explicitly configured provider and the provider reports comparable token counts.

## Boundaries across the four repositories

- AAS owns document retrieval, evidence receipts, LLM hypothesis expansion, operator review and orchestration.
- autogen owns deterministic TRAIN-only task/feature/pipeline design. AAS hypotheses are not training labels and do not authorize validation/final-data access.
- DOR owns mechanism-structure posterior updates and advisory experiment ranking. It still requires reviewed forward solvers, declared simulation banks and truth quarantine; a language-model hypothesis is not a solver or evidence.
- torch_like owns actual diagnostic algorithm implementations. Its fault-source mapper produces candidate-source support, not causal root-cause probabilities.

This increment reuses the currently pinned autogen and DOR interfaces and the existing torch_like API. It does not change those provider repositories or infer that their independent research branches are production-qualified.

## Acceptance

- Offline tests prove exact source offsets/hashes, distant scope-clause preservation, hard-budget abstention, one-call behavior, cache behavior and rejection of unknown evidence IDs.
- Existing P1-C Linux/Windows/browser contract workflow remains the integration gate.
- Live token savings, semantic accuracy and real-device generalization are separate claims and are not inferred from passing contract tests.
