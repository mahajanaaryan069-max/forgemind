"""Shared state schema for the ForgeMind autonomous software company pipeline."""

from typing import Any, TypedDict


class ForgeState(TypedDict):
    goal: str
    prd_md: str
    openapi_schema: str
    files: dict[str, str]
    ast_logs: list[str]
    diffs: list[str]
    agent_metrics: list[dict[str, Any]]
    playbook_hits: int
    security_report: dict[str, Any]
    intelligence_report: dict[str, Any]
    trust_score: int
    token_used: int
    token_ceiling: int
    tokens_saved_pct: int
    retry_count: int
    status: str  # idle | planning | awaiting_approval | building | verifying | done | halted | error
    approved: bool
    error: str


def create_initial_state(goal: str = "", token_ceiling: int = 25000) -> ForgeState:
    """Return a clean initial ForgeState dictionary."""
    return ForgeState(
        goal=goal,
        prd_md="",
        openapi_schema="",
        files={},
        ast_logs=[],
        diffs=[],
        agent_metrics=[],
        playbook_hits=0,
        security_report={},
        intelligence_report={},
        trust_score=0,
        token_used=0,
        token_ceiling=token_ceiling,
        tokens_saved_pct=0,
        retry_count=0,
        status="idle",
        approved=False,
        error="",
    )
