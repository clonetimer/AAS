# P1-C R4.12 — Goal-grounded candidate retrieval and clarification

Status: candidate implementation; CI and semantic evaluation pending. No main merge.

R4.11 compact Qwen2.5-1.5B selected or clarified exactly 1/8 authored development cases, with 2,092 provider-reported total tokens and nine false positive selections (run 46261976192). The selector is retained unchanged as an explicit research option, not the default.

R4.12 uses the existing reviewed R2.2 relation catalog, exact observable channel names, mechanically expanded names, bounded engineering quantity terms and explicit mechanism-family cues. Specific phrases take precedence over overlapping generic terms. Each conjunctive target must resolve independently; alias collisions, absent observables, unsupported/contradicted candidates, negation, disjunction and ambiguous families abstain. Reversal alone is not treated as proof of hysteresis. The original source-derived candidates and scope are unchanged.

The default workbench selection route now requires no model configuration or generation. It returns an auditable relevance receipt (goal, vocabulary, candidate pool, source plan and selected plan digests), exact goal spans and alternatives for clarification. The selected advisory DAG uses the existing deterministic compiler. The separate explicit experimental R4.11 button preserves the previous one-call ceiling, output-ID validation and consent requirement; it is not a fallback. No solver execution, automatic retest, cloud transmission by the default route, diagnosis or actuation is authorized.

Evaluation: compare with the unchanged 8-case R4.11 development cohort; run authored stress cases for entity linking, term boundaries, multiple targets, ambiguous same-pair structures, missing observations and contraindicated evidence. These are development and software-conformance cases, not independently held-out, externally validated, or evidence of LLM understanding. Report all failures and false selections. A separately authored/reviewed holdout and a bounded residual-model comparison are future gates. No increase to the model size or algorithm library in this increment.
