# P1-C R4.9 — Real local model results

Status: completed exploratory negative result. No production promotion.

## Frozen experiment

- Run: https://github.com/clonetimer/AAS/actions/runs/46244606528
- Source revision: \`348bf711d7df307fb679215b4fc54343f9477f45\`
- Model: \`qwen2.5:1.5b\`, Q4_K_M, Ollama local-only
- Cohort: 8 author-authored synthetic cases, 5 positive cases with 6 required hypotheses, 3 negative/underdetermined cases
- Arms: A full document/full schema; B retrieved context/full schema; C retrieved context/family-pruned schema; D compact candidate representation
- Calls: 32 attempted generations; no retry and no cloud fallback
- Output cap: 512 tokens per attempt
- Frozen corpus SHA-256: \`2e05d61ee8d5e971d97261eb261d67a337be32a1\`
- Artifact: \`p1c-r49-real-model-evidence\`, artifact ID \`15303423786\`
- Artifact ZIP SHA-256: \`cf758b2957bb128855fc292aeb0ac5bdb5bd4ff71697e89408d39f953210f471\`

## Results

| Metric | A full | B retrieval | C pruned | D compact |
|---|---:|---:|---:|---:|
| Validated structured responses | 0/8 | 1/8 | 1/8 | 2/8 |
| Exact semantic cases | 0/8 | 0/8 | 0/8 | 0/8 |
| Exact advisory plans | 0/8 | 0/8 | 0/8 | 0/8 |
| Positive TP / FP / FN | 0 / 0 / 6 | 0 / 0 / 6 | 0 / 0 / 6 | 0 / 1 / 6 |
| Correct negative abstentions | 0/3 | 0/3 | 0/3 | 0/3 |
| Input tokens | 4166 | 3415 | 3415 | 3519 |
| Output tokens | 3063 | 2934 | 1898 | 1139 |
| Total tokens | 7229 | 6349 | 5313 | 4658 |
| Median wall time (ms) | 24094 | 20036 | 8923.5 | 9343 |

Paired total token reductions versus A:
- B: 12.17%
- C: 26.50%
- D: 35.57%

These are real provider-reported counts from this model run. They do **not** indicate a successful solution: all arms scored zero exact semantic and zero exact advisory-plan cases. D had one positive false candidate and an empty, question-free response on one negative case. No arm demonstrated safe, correct abstention.

## Failure analysis

Observed failure modes:
1. Free-form channel fields contained prose or wrong channel IDs; several outputs referenced the same input/output channel.
2. Evidence IDs were replaced by source quotations, duplicated, or assigned to irrelevant clauses.
3. The model over-produced candidates and repeated assumption/question codes; some generations hit the 512-token ceiling.
4. It conflated tracking, affine, saturation, hysteresis and context-dependent families.
5. It marked explicitly conditional relationships as all-scope.
6. On negative/underspecified cases it often fabricated a concrete relation or returned an empty answer without a clarification question.

## Decision

- Do not promote D or any of A–D to the production planner.
- Retain the measured token reductions as a cost-only result, not a quality improvement.
- The bottleneck is semantic grounding and calibrated abstention, not only schema size.
- Next increment: local evidence-first candidate extraction from exact source spans and explicit channel names; only ask the model to resolve residual ambiguity among prevalidated candidate IDs. A deterministic verifier checks family, direction, scope, evidence, and task dependencies before any plan is exposed.
- Keep the free-form hypothesis expander as an experimental comparison path until it demonstrates semantic correctness on a larger, independently reviewed cohort.

## Limitations

The cases are authored synthetic fixtures, not device data or an independent expert-held-out set. The 1.5B quantized model is only one model/serving configuration. Results do not establish general model capability or real equipment diagnostic performance.
