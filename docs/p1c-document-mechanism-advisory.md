# P1-C R3.4/R3.5 document mechanism advisory and provenance

R3.4 provides bounded local BM25/keyword retrieval, full-submitted-text conservative limitation scanning, relation extraction only through the reviewed catalog, original evidence offsets and SHA-256, and an advisory dependency DAG. It does not call an LLM, does not claim complete scope verification, and does not auto-execute.

R3.5 adds an in-memory, 15-minute, 64-entry opaque document receipt. A receipt binds the exact copied mechanism excerpt, unchanged equipment/goal/channel/unit/time/context scope, reviewed catalog digest, relation direction, original document SHA-256 and evidence-span offsets/hashes. The constrained planner verifies the receipt and attaches a provenance record; the existing operator-approved planner provenance then carries this record into the frozen AAS plan and report. Editing the excerpt, goal, equipment, units, selected channels, or relation invalidates the receipt. Receipt is not durable across service restart; users must re-run local extraction. The original full document is not persisted by this receipt.

The provenance attests which user-supplied bytes and excerpt were used, not who authored the manual, its revision authenticity, physical correctness, or full-scope truth. Human review of the complete source remains mandatory. The document extractor remains limited to the existing simultaneous tracking and affine-response relation catalog. It is not general semantic extraction, PDF/table/figure parsing, or multi-relation provider execution.

Acceptance requires Linux/Windows contract tests, Chromium end-to-end proof through freeze/report, receipt tamper/scope/expiry tests, and retention of the original R3.4 limitations. Independent device-disjoint manuals and expert review are still required for generalization claims.


R3.6 adds deterministic, relation-specific evidence requirements to the versioned AAS-ADVISORY-TASK-DAG/2 for the existing DOR review boundary. R3.7 also declares the exact DOR/ISGN Active Discovery advisory contract for unresolved competing mechanisms: only advisory-only posterior output is considered, a unique structure requires STABLE evidence and complete hypothesis-space coverage, and LIVE execution/truth/payload/diagnostic claims remain forbidden. AAS includes a strict validator for that DOR contract; it does not launch ISGN or execute experiments. Tracking relations request unit-definition, sample-alignment, trusted-normal-reference, context-coverage and chronological-validation checks. Affine-response relations request normal-only fitting, input-range coverage/no extrapolation, context coverage, residual/linearity/lag review and chronological validation. Each requirement names the relevant evidence roles. Missing evidence is routed to operator input; no automatic DOR retest, threshold adjustment or model execution is authorized. The workbench displays these checks. This is a planning checklist, not a substitute for DOR's actual calibration metrics or a physical qualification result.


## R3.8 actual offline Active Discovery (optional source runtime)

Reuses the exact DOR commit 604fea653fb9f3f640ac2693496fff24d5dcd097 and the two source blobs for ISGN Active Discovery and DOR advisory firewall. Prepare explicitly from a local DOR checkout:

    python -m scripts.server.diagnostic_active_discovery --prepare-dor upstream/dor --providers runtime/diagnostic_discovery

Use the existing dedicated Python 3.11 numerical environment (AAS_DESIGN_PYTHON), optionally configure AAS_DISCOVERY_PROVIDER_ROOT. Existing portable anomaly runtime/roster and main releases are not changed. Authenticated workbench endpoint accepts at most 2 MB of structured JSON (AAS-OFFLINE-ACTIVE-DISCOVERY/1); example fixture in tests/test_p1c_active_discovery.py. Candidate bank, observation vector, declared remaining budget and safety flags only; rejects LIVE, arbitrary fields, missing repeat coverage, duplicated interventions, nonfinite values and truth inputs. Source authenticity and hidden truth are operator declarations, not independently verifiable. No database access or automatic use of the current dataset. Fixed source modules are executed in a separate Python worker with a timeout, not an OS sandbox.

Actual upstream ParticleSimulationBank, ParameterParticleSMC sequential updates (no resampling), information-gain/cost ranking, predictive adequacy, stability and identifiability feed the actual DOR advisory bridge, followed by AAS's independent contract validator. Equal structure priors; no LLM calls. No automatic experiment execution or evidence acquisition, no claim of arbitrary device understanding. The workbench shows conditional posterior and next offline evidence recommendation. It does not alter the single-relation freeze/run path or automatically link the bank to a specific LLM proposal.

A downloadable synthetic JSON is provided in the workbench. Chromium acceptance executes its actual pinned numerical worker, rather than mocking the DOR reply. The sample is explicitly not equipment data.

Synthetic paired replay comparison: 8 episodes, fixed-first versus information-gain policy with the same bank, cost, observations generated outside the worker and evaluator-only truth. Report entropy, true-structure posterior mass, observed gain, uniqueness state and tokens, retain all results. This is an intentionally separable synthetic scenario, not evidence of general industrial or field performance.

Runtime qualification: retain the configured virtual-environment interpreter path rather than resolving its symlink to a system Python. Require the existing numerical-runtime NumPy 2.2.6 pin in both worker and returned receipt.


R3.9 adds optional one-shot LLM hypothesis expansion for cases where the curated relation catalog is insufficient. The prompt is deliberately compact (equipment, goal, original clauses, selected observable channels only), output capped at 512 tokens, one generation attempt, and cached by model + normalized evidence. Candidate structures cite only existing source-clause/channel IDs; fabricated references, hidden contradictions, unsupported scope claims and missing family-specific assumptions are rejected. A deterministic solver-readiness contract maps each family to required inputs/outputs. No parameter values, equations, thresholds, simulated samples, posterior probabilities, diagnosis or execution authorization are generated. New model families remain blocked until a domain expert defines and validates a forward-solver adapter and produces an actual simulation bank. This is a planning aid, not autonomous physics discovery.


## R4.0 — evidence-bound first-order lagged-response adapter

AAS adds an optional AAS-LAGGED-SOLVER-REQUEST/1 adapter for one narrow candidate family: scalar, uniformly sampled, first-order stable ARX with integer sample delay. It requires an explicitly reviewed lagged_response hypothesis, exact source-clause citations, matching observable channel IDs/units, and at least three operator-declared normal simulation training sequences. It fits a bounded delay grid (0–3 samples) using deterministic sequence bootstrap, then simulates a bounded per-particle/per-experiment bank with residual resampling and eight normalized trajectory features. The generated bank is passed to the existing pinned ISGN worker and DOR advisory firewall. The workbench exposes a separate optional upload, synthetic example JSON and result summary.

The adapter always declares the hypothesis space incomplete and keeps higher-order, nonlinear and context-dependent alternatives unresolved. It never certifies a unique physical mechanism, reads final/hidden truth, accepts LIVE experiments, calls the LLM, executes experiments or changes the frozen AAS plan. Input normal-simulation and calibration-replay provenance is operator-declared and not independently verified. This is not a generic solver for all lagged-response hypotheses; no saturation, hysteresis or context-switch solver is included. Candidate and fit results require domain-expert review before scientific use.

The lagged solver computes a canonical digest over the exact candidate hypothesis plus its cited source-evidence text. This is a content-integrity binding only; the adapter does not cryptographically attest that the candidate originated from a particular LLM call. The operator must review the candidate and its source citations.

## R4.1 — scenario-disjoint time-series validation for the lagged solver

The lagged solver request is versioned to AAS-LAGGED-SOLVER-REQUEST/2. It now requires at least three training simulation sequences and four separate validation simulation sequences. Every sequence has an explicit scenario_id; train, validation and any calibration replay must use disjoint scenario IDs. Sequence time must be strictly increasing and uniformly sampled, with a common sample interval. A validation sequence is evaluated as a complete ordered episode, not as randomly shuffled time points.

The solver fits parameters and bootstrap particles from training sequences only. Validation is a separate model-selection channel:
- For each candidate delay, an ensemble median forecast is rolled recursively from the first observed output state; after the initial state, later measured outputs are never fed back (free-run / no teacher forcing).
- The zero-delay ARX model is the baseline. Delayed candidates are compared using paired per-scenario relative RMSE improvement.
- A deterministic scenario bootstrap (2,000 replicates) estimates the improvement interval. Bonferroni correction controls the familywise alpha across the nonzero delay candidates. A delayed model is marked SUPPORTED_PREDICTIVE_GAIN only when at least eight validation scenarios are supplied and the lower corrected interval exceeds a 5% practical improvement threshold. With four to seven scenarios the same interval can only produce PROVISIONAL_PREDICTIVE_GAIN_SMALL_N; otherwise it is NO_PRACTICAL_GAIN or INCONCLUSIVE. Scenario ID separation is checked, but actual source independence remains operator-declared and unverified.
- The selected delay is a predictive model-selection advisory for the supplied simulation scenarios, not a posterior, physical mechanism certification or a final test result.

Validation sequences and their outputs are not copied into the ISGN particle bank or observation list. They are not used to fit parameters or update ISGN posterior weights. Only the separately declared SIMULATION_REPLAY_CALIBRATION observations enter the ISGN evidence update. Tests explicitly mutate validation outputs and verify that fitted training parameter summaries remain unchanged while validation metrics change; they also reject scenario overlap, final-test role leakage, insufficient validation episodes and non-monotonic time.

The UI reports per-delay free-run RMSE, relative gain, familywise corrected interval and status. The synthetic fixture contains four distinct validation scenario IDs, so any gain remains exploratory and explicitly provisional; eight scenarios are the minimum for a non-provisional validation status. Scenario source independence is not independently verified. The fixture is an intentionally separable ARX(1) delay-2 simulation and is a software-path test only. No independent equipment accuracy or real-world generalization claim is made.

Method basis:
- Hewamalage et al., Forecast evaluation for data scientists: common pitfalls and best practices, Data Mining and Knowledge Discovery (2023): out-of-sample evaluation, sequential dependence, suitable baselines, and multiple-comparison correction. https://doi.org/10.1007/s10618-022-00894-5
- Cerqueira et al., Evaluating time series forecasting models: An empirical study of performance estimation methods, Machine Learning (2020): temporal evaluation and blocked approaches. https://doi.org/10.1007/s10994-020-05910-7
- Lones, Avoiding common machine learning pitfalls, Patterns (2024): temporal cross-validation and preprocessing leakage. https://doi.org/10.1016/j.patter.2024.101046

R4.1 deliberately does not add another solver family before this validation contract passes on both operating systems and in the real browser path.
## R4.2 — robustness matrix and evidence-routed hypothesis schema

### Evidence-routed schema pruning
The hypothesis expander now deterministically routes the source clauses to a compact family-specific JSON Schema before the single model call. Lexical evidence cues select only relevant families and their assumption/signal enums; `unknown` is always retained as an abstention path. The server validator independently rejects any family outside the routed schema, so this is not just a prompt hint. The cache key includes the reduced schema and version. The UI reports full-schema vs selected-schema byte counts, selected family set and the provider's actual input/output token usage.

Schema byte reduction is not reported as token reduction. Exact token savings depend on the provider tokenizer and how it accounts for constrained-output schemas; they must be measured from real provider usage. The current fake-provider contract tests return a fixed input-token count and therefore validate accounting and routing, not live token savings. No claim of a new real-model token reduction is made in R4.2.

### Lagged solver robustness and shift abstention
Added a five-case synthetic robustness matrix, all with eight training and eight scenario-ID-disjoint validation episodes: clean baseline at 0.1 s sampling, faster 0.05 s sampling with the same physical delay represented by two samples, high observation noise, weak excitation plus high noise, and within-episode parameter drift. The evaluator's true delay and drift flags are kept outside the solver request and ISGN bank.

The validation report now includes early- vs late-episode free-run RMSE. A conservative distribution-shift heuristic raises a review warning when the median late/early RMSE ratio is at least 1.8 and at least 75% of validation episodes show late error growth. When triggered, the system suppresses delayed-model predictive support and returns DISTRIBUTION_SHIFT_SUSPECTED_REVIEW_REQUIRED rather than forcing a delay choice. This is a heuristic alert, not causal proof of parameter drift.

The workflow runs the robustness matrix on Linux and Windows and archives per-case model validation and actual pinned ISGN/DOR advisory outputs. All cases are explicitly synthetic software qualification; they do not establish field robustness or cross-device generalization.

Method note: the dynamic schema approach follows schema retrieval/pruning work for large structured extraction (SchemaRAG, 2026) and compact structured reasoning (PRISM, EMNLP 2025). The time-series stress protocol retains chronological scenario separation, simple zero-delay baseline, and explicit abstention under distribution shift. Relevant sources: https://arxiv.org/abs/2607.00008 ; https://aclanthology.org/2025.emnlp-main.517/ ; https://link.springer.com/article/10.1007/s10618-022-00894-5 .
### Live token A/B measurement (operator-run, not CI)
To measure actual provider-reported usage rather than infer token savings from schema bytes, configure the intended local Ollama model and run:

    AAS_PLANNER_PROVIDER=ollama AAS_PLANNER_MODEL=qwen2.5:1.5b AAS_PLANNER_PORT=11434 python -m scripts.benchmark_p1c_hypothesis_schema_pruning --output evidence/hypothesis-schema-ab.json

The script makes paired full-schema/pruned-schema calls on four fixed mechanism cases, reports provider input/output token counts and validates source/channel references. It makes eight real model calls and performs no automatic retry. For OpenAI, both `AAS_PLANNER_ALLOW_CLOUD=1` and the explicit `--allow-cloud` flag are required; the normal interactive per-request consent gate is not bypassed in the application, but this benchmark flag is the operator's explicit authorization for the benchmark run. The current CI uses labelled fake Ollama responses and therefore does not qualify as a live token A/B result.

R4.2 CI qualification: five synthetic robustness cases are run through the solver and actual pinned ISGN/DOR worker on Linux and Windows. The benchmark artifact is not device qualification. The separate live token A/B script is intentionally not run in CI because CI does not have an approved model endpoint.
## R4.2 — robustness matrix and evidence-routed hypothesis schema

### Evidence-routed schema pruning
The hypothesis expander now deterministically routes original source clauses to a compact family-specific JSON Schema before the one permitted model call. Lexical evidence cues select relevant families and their assumption/signal enums; unknown is always retained as an abstention path. The server validator independently rejects any family, assumption or signal outside the routed schema, so this is not merely a prompt hint. The cache key includes the reduced schema and expansion version. The workbench reports full-schema vs selected-schema byte counts, selected family set and provider-reported input/output tokens.

Schema byte reduction is not equated with token reduction. Exact token savings depend on the provider tokenizer and whether constrained-output schemas are counted as prompt tokens. The CI uses labelled fake Ollama replies with a fixed token counter, so it validates routing, schema correctness and accounting, not live token savings. A separate paired full-vs-pruned live-provider A/B script is provided at scripts/benchmark_p1c_hypothesis_schema_pruning.py; it performs eight model calls across four cases with no retries and records actual provider usage. It has not yet been run against an approved live Qwen endpoint, so no new live-model token reduction is claimed.

### Lagged solver robustness and distribution-shift abstention
Added a five-case synthetic robustness matrix. Each case has eight training scenarios, eight disjoint validation scenarios, and two separately identified calibration replay interventions so the DOR leave-one-intervention-out stability check can execute. The evaluator's true delay and drift flags remain outside the solver request and ISGN particle bank. Cases cover: clean 0.1 s sampling; faster 0.05 s sampling representing the same 0.1 s physical delay as two samples; high observation noise; weak excitation plus high noise; and within-episode parameter drift.

Observed synthetic results: the clean case selected one sample of delay; the faster-sampling case selected two samples; the high-noise case retained the one-sample delay; weak excitation/high noise fell back to the zero-delay reference without a supported delay gain; and within-episode drift triggered DISTRIBUTION_SHIFT_SUSPECTED_REVIEW_REQUIRED and suppressed delay selection. These are five designed software qualification cases, not estimates of field robustness.

The validation report now includes early-vs-late free-run RMSE. A conservative distribution-shift heuristic raises a review warning when the median late/early RMSE ratio is at least 1.8 and at least 75% of validation episodes show late error growth. When triggered, the system suppresses delayed-model predictive support and abstains rather than forcing a delay choice. This is a heuristic distribution-shift alert, not causal proof of parameter drift.

Each case is also passed through the exact pinned ISGN/DOR worker using two independent calibration replays. The hypothesis-space coverage flag remains false and higher-order/nonlinear/context-dependent candidates remain unresolved; therefore the advisory is not allowed to certify a unique physical mechanism. This is intentional fail-closed behavior.

Method basis: SchemaRAG motivates retrieval/pruning of large structured output schemas; PRISM motivates compact structured context and cache-aware representations; time-series evaluation literature motivates chronological scenario splits, simple baselines, and explicit handling of non-stationarity. Sources: https://arxiv.org/abs/2607.00008 ; https://aclanthology.org/2025.emnlp-main.517/ ; https://link.springer.com/article/10.1007/s10618-022-00894-5 .
R4.2 observed run details (Linux synthetic robustness artifact): clean 0.1 s, fast 0.05 s, and high-noise cases selected the expected one-/two-sample delay and reported predictive adequacy ADEQUATE plus evidence stability STABLE. Weak-excitation/high-noise selected the zero-delay reference, had no supported delay gain, and reported evidence stability UNSTABLE. The within-episode drift case raised DISTRIBUTION_SHIFT_SUSPECTED_REVIEW_REQUIRED and did not select a delay model. All five remain HYPOTHESIS_CLASS_INADEQUATE at the mechanism-identifiability layer: Active Discovery is an experiment-planning advisory, not the existing ISGN certification/differential mechanism-identity path. This is an intentional separation of model predictive comparison from certified mechanism identity.
## R4.3 — static two-sided saturation solver

### Physical scope
Added a dedicated `STATIC_TWO_SIDED_SATURATION_CLIP/1` forward solver for the narrow memoryless scalar relation:

    y = b + g * clip(u, L, U) + epsilon

`L` and `U` are input-domain lower/upper saturation knees; the response is affine in the interior and constant beyond either knee. The adapter is intentionally not a general nonlinear solver. It rejects one-sided saturation, dead-zone, hysteresis, dynamic lag, rate-dependent saturation and context switching. Every training and validation episode is a monotonic increasing or decreasing sweep; both directions are required so the static-memoryless assumption can be challenged.

### Identification and safeguards
- Uses bounded quantile-grid search for candidate lower/upper knees and ordinary least squares for intercept/gain at each candidate pair. Model complexity is compared with an affine baseline using BIC.
- Requires observable lower and upper flat regions plus an interior linear region. It estimates local slopes in all three regions and rejects a candidate when the plateau-to-interior slope ratio exceeds 0.35. This prevents a purely linear or weak-range sweep from being relabelled as saturation.
- Requires at least 6 normal simulation training episodes and 8 scenario-ID-disjoint validation episodes, with at least 2 increasing and 2 decreasing episodes in each split. It also requires 2 distinct calibration replays (one per direction) and two unobserved simulation profiles for ISGN planning.
- Parameter particles are generated by deterministic sequence bootstrap, not point-wise resampling. The solver compares saturated and affine models on complete validation episodes, using paired per-episode RMSE gain, 2,000 scenario-bootstrap replicates and a 5% practical-improvement threshold.
- A separate direction-consistency check bins validation outputs by common input range and compares increasing vs decreasing sweeps. If directional dependence exceeds 5% of output span, the solver returns `HYSTERESIS_OR_DIRECTION_DEPENDENCE_REVIEW_REQUIRED` and does not select the static saturation model.
- Validation outputs are never used for fitting or ISGN observations. Two independent calibration replays enter the ISGN evidence update. Candidate-space coverage remains false; the DOR advisory cannot certify a unique mechanism.

### Evidence-routed model contract
The LLM hypothesis expander now maps a `saturation` candidate to `STATIC_TWO_SIDED_SATURATION_CLIP/1` with explicit scope `two_sided_static_memoryless` and a list of unsupported alternatives. The operator still reviews the candidate and supplies normal simulation sweeps. No additional LLM call is required to fit the model or perform ISGN/DOR planning.

### Research basis
- Pupeikis, R. (2005), *On the Identification of Wiener Systems Having Saturation-like Functions with Positive Slopes*, Informatica 16(1), 131–144. The paper describes piecewise-linear saturation-like nonlinearities, threshold estimation and least-squares identification from input/output data: https://doi.org/10.15388/Informatica.2005.089
- Pupeikis, R. (2006), *On the Identification of Hammerstein Systems Having Saturation-like Functions with Positive Slopes*, Informatica 17(1), 55–68: https://doi.org/10.15388/Informatica.2006.123
- *Input Design: A Method for Achieving Persistency of Excitation in Nonlinear Parameterized Systems*, IFAC Proceedings (2002), DOI: https://doi.org/10.3182/20020721-6-ES-1901.00434. The practical implication is that a sweep must excite the input range needed to distinguish plateau, interior and threshold parameters; narrow-range data cannot identify the knees.
- Dolanc and Strmčnik (2005), *Identification of nonlinear systems using a piecewise-linear Hammerstein model*, Systems & Control Letters 54(2), 145–158: https://doi.org/10.1016/j.sysconle.2004.08.002

All R4.3 qualification cases are synthetic software tests, not real actuator qualification or physical-threshold certification. A field deployment would need independently sourced calibration data, expert-approved safe sweep bounds, and device-disjoint validation.
### R4.3 synthetic robustness results (Linux, exact pinned ISGN/DOR worker)
- Clean two-sided saturation: selected `saturated_candidate`; estimated lower knee -0.8211 and upper knee 1.0000; plateau/interior slope ratio 0.00131; held-out validation RMSE improvement 95.13% (scenario-bootstrap 95% interval 94.96%–95.29%); directional dependence false; ISGN predictive adequacy ADEQUATE and evidence stability STABLE.
- Higher noise: selected `saturated_candidate`; same knees; validation RMSE improvement 83.94% (95% interval 83.47%–84.39%); directional dependence false; ISGN predictive adequacy ADEQUATE and evidence stability STABLE.
- Linear response without plateaus: abstained before ISGN; no saturation threshold estimated.
- Insufficient input range: abstained before ISGN; no saturation threshold estimated.
- Direction-dependent hysteresis: returned `HYSTERESIS_OR_DIRECTION_DEPENDENCE_REVIEW_REQUIRED`, selected model `NONE_REVIEW_REQUIRED`; DOR advisory remained non-certifying and proposed only an offline decreasing-sweep simulation (`probe_decreasing`), not an executed experiment.
- One-sided saturation: abstained before ISGN because the two-sided plateau contract was not satisfied.
- All six cases used synthetic data. High apparent predictive gains are fixture-specific and must not be interpreted as physical threshold accuracy or field performance. Even the clean/noisy cases remain `HYPOTHESIS_CLASS_INADEQUATE` for mechanism identity because the candidate hypothesis space is deliberately incomplete.

### R4.3 engineering acceptance
On the Linux/Python 3.11 contract job, the full P1-C and P0 regression set reported 231 passed, and the six-case saturation robustness benchmark completed through the actual pinned ISGN/DOR worker for all cases that met the solver contract. Final Windows/Python 3.8 and Chromium acceptance is tracked by the current branch Actions run; do not treat this Linux result alone as the final cross-platform release gate.
## R4.4 — joint lagged/saturation model portfolio and cross-family experiment planning

### Motivation and method
R4.3 provided separate ARX(1) lagged and static two-sided saturation adapters. Running both independently would duplicate Active Discovery and would not guarantee a common model prior or a paired cross-family validation. R4.4 introduces one portfolio orchestrator that accepts one reviewed candidate per family, fits both adapters against the same operator-declared normal simulation training episodes, compares them on exactly the same scenario-ID-disjoint validation episodes, and merges their simulation banks before one pinned ISGN/DOR call.

The method follows Bayesian model discrimination: model identity is treated as a random variable, candidate-family priors are explicit, and experiment planning uses expected information gain over the joint model posterior. Hainy et al. (2022) discuss model-indicator posteriors, mutual-information design criteria and simulation-based model discrimination. R4.4 uses the existing ISGN/DOR particle likelihood and information-gain ranking; it does not implement the paper's supervised-classifier approximation. Source: https://doi.org/10.1007/s11222-022-10078-2 .

### Shared evidence and adapter routing
- One request carries both reviewed hypotheses, their source-clause citations, common driver/response channel IDs and units, the same 8+ normal training and validation scenarios, two independent increasing/decreasing calibration replays, and two unobserved candidate simulation profiles.
- The portfolio validates channel identity and splits, then projects the shared request into each adapter's strict schema. If one family fails its physical/data contract, it is marked ABSTAINED and the other adapter may continue. If both fail, the portfolio refuses the run.
- Both adapters must return identical normalized experiment contracts and identical calibration observation vectors before their banks can be merged. Validation scenarios are never fitted or sent to the ISGN posterior.
- Cross-family predictive comparison aligns per-episode RMSE by scenario ID. It uses the per-scenario minimum of the available zero-delay ARX and affine-static reference models as a conservative reference envelope, 2,000 scenario-bootstrap replicates, and a 5% practical gain threshold. A candidate is selected only if it beats that common baseline; if multiple candidates pass but are not separated by the paired interval, the portfolio abstains from a unique selection.

### Equal family priors and bounded particle compression
- The joint ISGN request assigns 0.5 prior mass to each available mechanism family, then distributes that mass equally across structures within the family. Particle count therefore cannot silently give one family a larger prior merely because it has more fitted parameter particles.
- The active-discovery particle ceiling increases from 16 to 24 to accommodate the bounded two-family portfolio. The merger retains 2–4 deterministic parameter representatives per structure using max-min (farthest-point) selection in normalized parameter space; it never retains fewer than two. This preserves multivariate parameter spread better than selecting particles by insertion order. The bank remains bounded by the existing 2 MB request limit, 8-experiment limit and 24-particle ceiling.
- The synthetic portfolio run had 26 adapter particles before merging and 18 after representative compression (30.77% fewer). Its initial joint structure entropy was 2.29248 bits. The posterior entropy was approximately 4.94e-13 bits for this deliberately separable synthetic calibration fixture; this is not a field certainty estimate.

### R4.4 measured synthetic run
- Both adapters were READY. The ARX family had 3 fitted delay structures; the saturation family had affine and saturated structures. The family prior mass was 0.5 / 0.5.
- Cross-family paired validation selected `saturation__saturated_candidate` as the only candidate passing its within-family gate and common-baseline comparison. Its median validation RMSE was 0.009056; mean relative gain over the conservative per-scenario baseline envelope was 95.92% (scenario-bootstrap 95% interval 95.73%–96.13%).
- The lagged delay candidates did not pass their within-family gate because the free-run distribution-shift screen was triggered on the static saturation sweeps. They were not allowed to win by exploiting an incompatible data regime.
- One joint ISGN/DOR computation was executed for both adapters; the portfolio made zero LLM calls and consumed zero LLM input/output tokens. No next experiment was returned because the current synthetic posterior had no positive-utility candidate under the declared budget. This is explicitly scoped to the modeled particle bank; it does not imply that no globally useful experiment exists.
- ISGN returned `HYPOTHESIS_CLASS_INADEQUATE`. The posterior is a planning distribution over an incomplete candidate set, not mechanism certification. The combined lagged+saturation model, hysteresis, one-sided saturation, higher-order dynamics and context-dependent responses remain unresolved.

### R4.4 engineering acceptance
- Linux/Python 3.11: 243 passed; joint portfolio benchmark completed through the exact pinned ISGN/DOR runtime.
- Windows/Python 3.8: 243 passed; the same joint portfolio benchmark completed through the exact pinned ISGN/DOR runtime.
- Chromium: 6 passed, including the browser flow that uploads the shared portfolio example, invokes the joint endpoint and confirms that the LLM call counter does not increase.
- Final-head run: https://github.com/clonetimer/AAS/actions/runs/46235763267 .

### Token and cost accounting
- The joint portfolio does not add a hypothesis-generation LLM call. The optional hypothesis expander remains at most one bounded 512-output-token call; routing, solver fitting, cross-family validation and joint DOR/ISGN planning are deterministic numerical stages with zero LLM tokens.
- For a case where both adapters are active, two independent adapter-specific Active Discovery calls are replaced by one merged call. This is a 2-to-1 reduction in numerical planning invocations, not a claim of 50% fewer LLM tokens.
- The separate live Qwen full-schema/pruned-schema A/B remains unrun against an approved live endpoint. Actual schema-pruning Token savings remain unquantified.

### Research basis
- Hainy, M. et al. (2022), *Optimal Bayesian design for model discrimination via classification*, Statistics and Computing 32:25. https://doi.org/10.1007/s11222-022-10078-2 .
- Khan et al. (2026), *A Survey of Dynamic Token Computation in Transformers: Taxonomy, Stability, and Budget-Aware Evaluation*, IEEE Access 14, 119498–119537. https://doi.org/10.1109/ACCESS.2026.3720106 .
- Javalath et al. (2025), *PRISM: Efficient Long-Range Reasoning With Short-Context LLMs*, EMNLP 2025. https://aclanthology.org/2025.emnlp-main.517/ .

All R4.4 metrics are synthetic software qualification. Source independence is operator-declared, not independently verified; no real actuator data, human domain-expert review, device-disjoint validation or physical mechanism certification has been completed.
## R4.5 — correct cross-family selection after within-family validation

### Problem found in R4.4
R4.4's first cross-family selector compared each candidate against a per-scenario minimum of the zero-delay ARX and affine reference RMSE. Although this envelope is numerically conservative, it is selected using the validation outcomes themselves and is not a fitted deployable reference model. More importantly, when only one candidate passed its own within-family acceptance gate, the old logic still called it a cross-family winner. Passing one model's own baseline gate does not establish superiority over a competing mechanism family.

### Revised decision protocol
- First apply each adapter's pre-registered within-family gate: delayed ARX against its zero-delay reference, and static saturation against its affine reference plus plateau coverage and directional-consistency checks.
- Only candidates passing their own family gate enter cross-family selection. Ineligible models remain visible with their validation errors and gate status but cannot be declared winners.
- All candidates use exactly the same scenario IDs and complete per-episode validation outputs. Cross-family comparison is direct paired RMSE comparison between eligible candidates; no validation-selected oracle baseline is used.
- For every unordered eligible candidate pair, calculate paired per-scenario relative RMSE gains in both directions. Use deterministic scenario bootstrap (2,000 replicates) and Bonferroni-adjusted confidence intervals across all eligible model pairs. A candidate can win only if the lower corrected interval exceeds the 5% practical-gain threshold against every eligible rival.
- If no candidate passes its own gate, abstain. If exactly one passes, report `ONLY_ONE_CANDIDATE_PASSES_WITHIN_FAMILY_GATES_NOT_CROSS_FAMILY_IDENTIFIED` and leave `selected_model` null. If multiple pass but no one separates from every rival, report `MULTIPLE_CANDIDATES_NOT_DISCRIMINATED`. Only a candidate that beats every eligible rival can be called `CROSS_FAMILY_WINNER_SEPARATED`.
- The UI now shows within-family gate status, pairwise wins/rivals, corrected intervals and the reason for abstention.

### Tests added
- One eligible candidate is explicitly not labelled a cross-family winner.
- A candidate with a large, consistent paired advantage over its only rival is selected.
- Tied/ambiguous models abstain; three eligible candidates trigger Bonferroni adjustment across all three unordered model pairs.
- Browser test verifies the user-facing explanation of pairwise correction and abstention.

### Research basis
- Hainy et al. (2022), *Optimal Bayesian design for model discrimination via classification*, Statistics and Computing 32:25. Model discrimination should use explicit model priors and a design/decision criterion targeted at competing model identities: https://doi.org/10.1007/s11222-022-10078-2 .
- Rainforth et al. (2024), *Modern Bayesian Experimental Design*, Statistical Science 39(1), 100–114. Bayesian design should separate uncertainty objectives and account for the computational cost of nested inference: https://doi.org/10.1214/23-STS915 .
- Post-selection confidence bounds for prediction performance (2024), Machine Learning. Simultaneous inference and multiplicity correction are needed when several models are compared or selected using validation performance: https://doi.org/10.1007/s10994-024-06632-w .

R4.5 intentionally prefers 'not identified' over an unsupported winner. A posterior concentrated within the represented particle bank is not a certificate of physical mechanism identity while `hypothesis_space_coverage_complete` remains false.
R4.5 statistical correction refinement: because each unordered model pair is examined in both directions (A better than B and B better than A), the familywise Bonferroni denominator is the number of ordered directional tests, `2 × n_pairs`, not merely the number of unordered pairs. The reported `per_pair_alpha` is therefore `0.05 / (2 × n_pairs)`. This is deliberately conservative and prevents the two directional superiority claims from escaping multiplicity control.
## R4.6 — prior-predictive experiment design for unresolved lag-vs-saturation ambiguity

### Experimental design change
The shared portfolio fixture now includes four unobserved candidate interventions: fast increasing, fast decreasing, slow increasing and slow decreasing input sweeps. The slow sweeps use monotonic step-and-hold profiles across the same input range. A memoryless static saturation model should respond to the instantaneous input level, while a dynamic lag model predicts rate/history-dependent transients. The matched range and opposite directions make this a controlled model-discrimination design rather than simply adding more unrelated experiments.

### Prior-predictive planning test
Added `scripts/benchmark_p1c_prior_predictive_portfolio.py`. It first fits both adapters and constructs the shared particle bank, then deliberately clears calibration observations before the DOR/ISGN call. This tests whether the planner can propose a positive-information-gain experiment from the model prior alone, without relying on a calibration observation that has already collapsed the posterior. The benchmark requires at least one positive utility-per-cost design and a non-null advisory recommendation. It records initial structure entropy, ranked experiments, expected structure information gain, cost and the chosen profile. No LLM calls or experiment execution occur.

### Method basis
- Hainy et al. (2022), *Optimal Bayesian design for model discrimination via classification*, Statistics and Computing 32:25. The expected information gain is explicitly targeted at reducing uncertainty over the model indicator, rather than merely reducing parameter uncertainty: https://doi.org/10.1007/s11222-022-10078-2 .
- Rainforth et al. (2024), *Modern Bayesian Experimental Design*, Statistical Science 39(1), 100–114. Practical Bayesian design must account for nested computation and can use efficient Monte Carlo approximations: https://doi.org/10.1214/23-STS915 .
- *Making models disagree to learn how brains compute* (2026), Nature Reviews Neuroscience. Predicted-distribution disagreement can guide experiment design, but disagreement maximization, expected information gain and model-recovery accuracy are distinct objectives; this implementation therefore uses disagreement-inducing sweep profiles as candidates but lets pinned ISGN/DOR rank them by expected structure information gain: https://doi.org/10.1038/s41583-026-01070-0 .

R4.6 remains synthetic software qualification. A positive prior-predictive recommendation is a proposed simulation design only; it is not an actuator command, not evidence that the selected mechanism is true, and not a real-device experiment.
R4.6 benchmark hardening: calibration replays are now removed from the prospective candidate experiment list and their particle-bank entries are filtered out before the prior-predictive DOR call. The benchmark fails if any already-consumed calibration replay appears in the ranked candidates or is recommended. Only unobserved `probe_*` fast/slow sweep profiles can be recommended.
### R4.6 observed prior-predictive result (Linux/Python 3.11, exact pinned ISGN/DOR)
- With zero observations supplied to the joint posterior, initial structure entropy remained 2.292481 bits. The planner ranked exactly four unobserved probe profiles; both consumed calibration replays were excluded from the candidate set and their bank rows removed.
- Recommended profile: `probe_slow_decreasing`, expected structure information gain 2.163681 bits, utility per cost 2.163681, with no LLM calls or tokens. Other ranked profiles remained available as alternatives.
- This is an expected information gain under the declared synthetic particle prior, not observed information gain from a performed experiment. The recommendation is advisory only; no sweep was executed and no actuator command was generated.
R4.6 ranked-profile details: `probe_slow_decreasing` 2.163681 bits/cost; `probe_decreasing` 2.116547; `probe_increasing` 2.116081; `probe_slow_increasing` 2.066061. All four candidate designs were unobserved SIMULATION profiles with cost 1.0. The two calibration replay IDs were absent from both the prospective experiment list and the simulation bank passed to DOR.