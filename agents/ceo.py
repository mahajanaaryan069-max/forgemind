"""AI CEO agent: transforms a user goal into a concise PRD.md."""

from __future__ import annotations

from typing import Callable

from core.router import generate_text
from state import ForgeState

_CEO_SYSTEM = (
    "You are the AI CEO of ForgeMind, an autonomous software company. "
    "Produce crisp, concrete, engineering-ready Product Requirement Documents (PRDs) in Markdown. "
    "No fluff, no emojis, no buzzwords."
)


def run_ceo(state: ForgeState, kill_check: Callable[[], bool] | None = None) -> ForgeState:
    """Generate PRD.md with 3 concise user stories from state['goal']."""
    goal = state.get("goal", "").strip()
    if not goal:
        raise ValueError("Goal cannot be empty.")

    prompt = (
        f"Product Goal:\n{goal}\n\n"
        "Write a structured `PRD.md` containing:\n"
        "1. Product Title & 2-sentence Overview\n"
        "2. Exactly 3 concise User Stories (US-1, US-2, US-3) in 'As a / I want / So that' format with 2 acceptance criteria each\n"
        "3. Non-Functional Requirements (3 bullet points: security, validation, responsiveness)\n"
        "4. Out of Scope (2 bullet points)\n\n"
        "Keep the entire PRD under 320 words."
    )

    prd_md, _model = generate_text(
        role="ceo",
        prompt=prompt,
        state=state,
        system_instruction=_CEO_SYSTEM,
        temperature=0.2,
        kill_check=kill_check,
    )
    state["prd_md"] = prd_md
    return state
