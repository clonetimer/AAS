# P1-C R4.10 — Evidence-first mechanism understanding

Status: implementation candidate on the P1-C feature branch. Production promotion is blocked on Linux, Windows and Chromium CI plus independent domain review.

## Why R4.10

R4.9 ran Qwen2.5-1.5B Q4_K_M against eight frozen synthetic cases and four prompt/schema arms. Although the compact arm reduced aggregate provider-reported tokens by 35.57% versus the full-document arm, every arm scored 0/8 exact semantic cases and 0/8 exact advisory plans. The model confused families and channel direction, fabricated evidence references, repeated candidates, overclaimed scope, and failed to ask useful clarification questions. See \`P1C_R4_9_REAL_MODEL_RESULTS.md\` and Actions run 46244606528.

The result rules out "shrink the JSON and trust the same free-form generator" as a sufficient solution.

## New path

\`diagnostic_hypothesis_evidence.py\` implements a bounded evidence-first extractor:

1. Validate operator authorization and the same observable-channel/time/label metadata firewall used by the planner.
2. Split the complete submitted text into original source clauses. Keep exact offsets, verbatim text and SHA-256 for every clause. For role/family statements split across adjacent clauses, inspect bounded two/three-clause windows in document order, but never bridge blank-line paragraph boundaries; every contributing source span remains in the receipt.
3. Recognize only a small reviewed set of mechanism families: tracking difference, affine response, lagged response, two-sided saturation, hysteresis and context-dependent response.
4. Require an explicit direction template using exact selected channel names (e.g. X-to-Y, Y-tracks-X, or X-is-input/Y-is-response). Same units, co-occurrence or generic correlation never establishes direction.
5. Treat scope restrictions separately from mechanism cues. Attach channel-specific restrictions to the candidate; preserve explicit negative statements as conflicts; retain unsupported dead-zone and other families as unresolved.
6. Validate the candidate against the existing mechanism contract registry and compile the existing deterministic advisory DAG. Shared prerequisites are reused only for the same directed channel pair. Joint lag/saturation discrimination is suggested only when both candidates are explicitly supported on the same pair.
7. Return evidence and review tasks only. No LLM, DOR, autogen or numerical solver is invoked by this extraction route; no experiment, diagnosis, retest or frozen-plan change is authorized.

The existing one-shot free-form LLM expander remains a separate experimental path. R4.10 does not silently fall back to it when local extraction is uncertain. It asks for more evidence instead.

## Token and capability policy

- Explicitly grounded supported relations can be extracted and task-planned with 0 model calls and 0 model tokens.
- Ambiguous channel mapping, negative evidence, unsupported families and budget overflow abstain.
- A future model-assisted selector may choose only among source-bound, prevalidated candidate IDs. It must never invent channels, directions, source spans, equations or solver capabilities.
- Do not claim 0-token diagnosis: this route performs local parsing and planning only, not physical diagnosis or evidence acquisition.

## Verification

- \`tests/test_p1c_r410_evidence_first.py\` checks all eight R4.9 frozen cases, exact source offsets/hashes, candidate family/direction/scope/evidence, shared task prerequisites, joint DOR advisory, negative/unsupported abstention, English and Chinese direction templates, duplicate evidence merging, authorization and reserved-channel rejection.
- Existing Linux/Windows contract workflow now includes the R4.10 tests. Chromium browser acceptance exercises the workbench document path.
- Passing synthetic tests demonstrate conformance to the declared templates, not general language understanding, device correctness or generalization.

## Research grounding

The implementation follows verifier-first planning: candidate plans are grounded in documented capabilities and checked before any execution. It also borrows the idea of schema-aware task DAGs and deficit/prerequisite tracking. Planning quality is evaluated separately from execution quality; unsupported/unsolvable cases are explicit abstention tests.

References:
- Benedykciuk et al. (2026), *Plan-Then-Verify: Verifier-First Planning for Early Feasibility Validation in LLM Agent Systems*, Applied Sciences 16(21), 10828. https://doi.org/10.3390/app162110828
- Sun et al. (2026), *Agent Planning Benchmark: A Diagnostic Framework for Planning Capabilities in LLM Agents*. https://arxiv.org/abs/2606.04874
- Zhai et al. (2026), *HyperAgent: Planning and Acting over Tool-Schema Hypergraphs for Tool-Use LLM Agents*. https://arxiv.org/abs/2608.02650
- Reddy et al. (2026), *The Hidden Cost of Structured Generation in LLMs: Draft-Conditioned Constrained Decoding*. https://proceedings.mlr.press/v306/reddy26a.html

DCCD's draft-then-constrain approach is not adopted in this increment: it adds a second generation stage and does not solve semantic grounding for the 1.5B model in R4.9.

## CI evidence

- PR: https://github.com/clonetimer/AAS/pull/8
- Earlier R4.10 workflow run: https://github.com/clonetimer/AAS/actions/runs/46248671226 — Linux/Windows 281 passed each; Chromium 6 passed.
- Latest full P1-C contract/browser run: https://github.com/clonetimer/AAS/actions/runs/46261976211 on head `7d437ecf368df06c460a2efb4ccd42749c805c69`.
- Latest head: Linux/Python 3.11 **287 passed**; Windows/Python 3.8 **287 passed**; Chromium **6 passed**.
- Browser report identifies its model transport as `SYNTHETIC_FIXTURE`; this is UI/transport integration evidence, not a live LLM result.
- All three jobs completed successfully. This validates the software contracts on CI fixtures; it does not validate scientific semantics beyond the authored cases or certify real equipment.

## Limits

The parser is intentionally narrow and conservative. It does not claim arbitrary natural-language understanding. All current fixtures are synthetic; source authenticity, scenario independence, physical correctness and device-disjoint generalization remain unverified. Hysteresis and context-dependent families still have no approved forward-solver adapter. AAS owns the workbench and orchestration; autogen, DOR and torch_like remain separate providers and are not modified by this increment.
