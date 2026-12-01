"""Default per-agent output reserves for the token-budget gate.

Each reserve is the ``num_predict`` sent for that agent and the number of
tokens set aside for its answer when checking that a request fits the
configured context. They are sized from the agents' finite output contracts
(docs/architecture/model-context-budgeting.md) and are product policy:
review them against real usage. A response that needs more tokens than its
reserve is cut off by Ollama, fails JSON validation and is reported as a
failed operation; it is never silently accepted.
"""

from __future__ import annotations

from types import MappingProxyType

from app.contracts import AgentKind
from llm.token_budget import AgentBudgetPolicy

CROSS_MEETING_ANSWER_SCOPE = "cross_meeting_answer"

DEFAULT_OUTPUT_RESERVE_TOKENS = MappingProxyType(
    {
        AgentKind.SUMMARY.value: 1536,
        AgentKind.TASK.value: 2048,
        AgentKind.DECISION.value: 2048,
        AgentKind.FOLLOW_UP.value: 3072,
        AgentKind.INSIGHT.value: 2048,
        CROSS_MEETING_ANSWER_SCOPE: 2048,
    }
)


def default_agent_policies(
    *, safety_margin_tokens: int, max_output_tokens: int
) -> dict[str, AgentBudgetPolicy]:
    """Policies for every scope; reserves are capped by the output ceiling."""
    return {
        scope: AgentBudgetPolicy(
            output_reserve_tokens=min(reserve, max_output_tokens),
            safety_margin_tokens=safety_margin_tokens,
        )
        for scope, reserve in DEFAULT_OUTPUT_RESERVE_TOKENS.items()
    }


__all__ = [
    "CROSS_MEETING_ANSWER_SCOPE",
    "DEFAULT_OUTPUT_RESERVE_TOKENS",
    "default_agent_policies",
]
