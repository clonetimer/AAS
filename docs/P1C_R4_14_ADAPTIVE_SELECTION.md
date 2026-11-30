# P1-C R4.14 — Adaptive model-call policy and goal syntax

R4.13 head 70f710e: full CI green; old new-cohort 12/16, 7 calls, 1517 total tokens, FP=1. Local R4.12 9/16, FP=0. Autogen grounded bridge c1ecc00 full gates green. No production promotion.

R4.14 freezes another authored 16-case stress set (four device groups) at 148e64065a13b05760ef73217d813c0dc1a37414 before implementation, and preserves the R4.13 cohort as development data. Not an independent blind domain evaluation. The new route masks only bounded descriptive paired-condition compounds for local syntax checks, keeps exact original goal text and spans, requires a single explicit response, common directed pair and 2–3 distinct source-supported mechanisms, rejects unresolved source questions/negation/other observed targets, and sends one bounded model request only for descriptive residual behavior. Generic or missing intent returns clarification at zero model tokens; behavioral cues gate requests but do not choose a family. Model menu retains complete short evidence spans and bilingual meanings, common pair once, single allowlisted choice/NONE. No retries, cloud, or automatic execution.

Experiment: same two frozen cohorts, local R4.12, unchanged R4.13, R4.14 adaptive and R4.14 forced (benchmark-only). Force every structurally admitted same-pair synthetic case even if local route resolves it or generic intent could be clarified; same prompt/schema, seed and model as adaptive. Source/observable gates remain. Preflight requires exact candidate pools and structural admission for all 32 cases before any real-model request; report all errors and unknown usage. Alternate adaptive/forced order. Compare actual input/output tokens and semantic errors; do not claim savings vs the zero-call local baseline. Output cap 32; not a physical diagnosis.

Default workbench remains R4.12. Only explicit backend API policy r414_experimental is exposed; the force arm is never a product API policy. No changes to original gold, providers, or main.

## Initial R4.14-A result and targeted ablation

Exact implementation head 7039d76a5e2e087ee5f69a7efeaca33de4de2f12, [real run 46280332276](https://github.com/clonetimer/AAS/actions/runs/46280332276), [contract run 46280339031](https://github.com/clonetimer/AAS/actions/runs/46280339031). Both candidate pools and structural admission 32/32; no unknown usage. The R4.13 control was rerun (not substituted with historical data).

| Arm | Development exact | New stress exact | TP | FP | FN | Correct clarifications | Calls | Input/output tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Local | 9/16 | 8/16 | 9 | 0 | 15 | 8/8 | 0 | 0/0 |
| R4.13 | 13/16 | 12/16 | 18 | 2 | 6 | 7/8 | 15 | 3114/101 |
| R4.14-A adaptive | 10/16 | 9/16 | 11 | 0 | 13 | 8/8 | 15 | 3278/92 |
| R4.14-A forced | 7/16 | 4/16 | 3 | 0 | 21 | 8/8 | 32 | 6867/195 |

A adaptive uses 3370 vs 7062 total tokens for its own forced-call control (-52.3%), but is worse than R4.13 on exact relevance and misses, and uses more tokens. Do NOT promote. The cause cannot be assigned to bilingual content alone because both gate and prompt changed.

R4.14-B isolates the prompt change: keep the exact R4.14-A intent gate, shortlist, limits and receipt policy, reuse the R4.13 system string, candidate family label and meaning protocol without rewriting. Compare adaptive vs forced using the same prompt again and record variant identity. Both cohorts already seen; this ablation is development evidence, not independent generalization. The original A remains reproducible with CLI --prompt-variant r414. Dedicated real workflow now uses --prompt-variant r413. No automatic activation.