# P1-C R2.2: goal-grounded zero-token routing

Additive R2.2 on PR #8, not main. Preserve reviewed source spans, aliases, unit/scope/direction validation, operator confirmation, and cloud consent.

## Behavior
- For multiple valid relation options, require an exact selected response column name in the goal; only one response may match.
- Negative language, multiple targets, driver-only references and implicit synonyms abstain.
- New local route LOCAL_GOAL_GROUNDED_PROPOSAL has zero model calls. Forced retrieval and local unique-option controls remain unchanged.
- No physical truth inference, raw telemetry or protected role access.

## Acceptance
- Focused regression: python -m pytest -q tests/test_p1c_goal_grounding.py tests/test_diagnostic_planner_retrieval.py tests/test_diagnostic_mechanism_planner.py
- Require Linux and Windows CI and repeat actual 21-case benchmark before claiming observed quality or savings.
- Do not auto merge or promote scientific/device qualification.

## Development experience
Prefer deterministic evidence-grounded local decisions over increasing LLM size. Preserve abstention on conflict rather than inventing causality.