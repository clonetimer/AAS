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
