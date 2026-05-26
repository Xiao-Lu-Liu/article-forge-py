"""Article workflow specification.

Python-native contract definitions for actors, artifacts, round policy,
and release gates — directly mirroring workflow-spec.yaml.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.workflows.article.artifact_paths import (
    ARTIFACT_PATTERNS,
    STABLE_ARTIFACTS,
    VERSIONED_ARTIFACTS,
)

# ------------------------------------------------------------------
# Actor definitions
# ------------------------------------------------------------------


@dataclass
class ActorSpec:
    """Definition of an article workflow actor."""

    name: str
    execution_context: str
    prompt_file: str
    responsibility: str
    allowed_tools: list[str] = field(default_factory=list)


ACTORS: dict[str, ActorSpec] = {
    "intent_clarifier": ActorSpec(
        name="intent_clarifier",
        execution_context="main_or_independent_session",
        prompt_file="intent-clarifier-agent.md",
        responsibility="Restate the writing mission, surface ambiguity, propose angle options, and recommend the clearest article goal before planning.",
        allowed_tools=["fs_write", "human_input"],
    ),
    "researcher": ActorSpec(
        name="researcher",
        execution_context="independent_session",
        prompt_file="researcher-agent.md",
        responsibility="Collect and classify source material, separate primary from secondary sources, and identify evidence gaps before planning.",
        allowed_tools=["fs_write", "web_search"],
    ),
    "planner": ActorSpec(
        name="planner",
        execution_context="independent_or_main_session",
        prompt_file="planner-agent.md",
        responsibility="Synthesize intent plus research into a brief, define acceptance criteria, write contract-v{round}.json, and revise the plan after review feedback.",
        allowed_tools=["fs_write"],
    ),
    "contract_validator": ActorSpec(
        name="contract_validator",
        execution_context="independent_session",
        prompt_file="contract-validator-agent.md",
        responsibility="Validate that plan and contract are executable, cover intent, and have sufficient sources before human approval.",
        allowed_tools=["fs_read", "fs_write"],
    ),
    "writer": ActorSpec(
        name="writer",
        execution_context="main_session",
        prompt_file="writer-agent.md",
        responsibility="Execute the current plan faithfully and produce the draft for that round.",
        allowed_tools=["fs_read", "fs_write"],
    ),
    "reviewer": ActorSpec(
        name="reviewer",
        execution_context="independent_session",
        prompt_file="reviewer-agent.md",
        responsibility="Evaluate the draft against the brief, the research boundaries, and the current plan, with explicit score and verdict.",
        allowed_tools=["fs_read", "fs_write"],
    ),
    "fact_checker": ActorSpec(
        name="fact_checker",
        execution_context="independent_session",
        prompt_file="fact-checker-agent.md",
        responsibility="Verify factual, interpretive, and time-sensitive risk before final release.",
        allowed_tools=["fs_read", "fs_write"],
    ),
    "finalizer": ActorSpec(
        name="finalizer",
        execution_context="main_session",
        prompt_file="writer-agent.md",
        responsibility="Resolve fact-check blocking items and produce the final article.",
        allowed_tools=["fs_read", "fs_write"],
    ),
}


# ------------------------------------------------------------------
# Round policy
# ------------------------------------------------------------------

ROUND_POLICY: dict[str, Any] = {
    "max_rounds": 3,
    "pass_threshold": 70,
    "stop_conditions": [
        "review_verdict == pass and review_score >= pass_threshold",
        "round > max_rounds",
        "workflow blocked by missing sources or unresolved structural conflict",
        "article goal remains unclear after intent clarification",
    ],
}


# ------------------------------------------------------------------
# Release gates
# ------------------------------------------------------------------


def review_pass_gate(review_verdict: str | None, review_score: int | None) -> bool:
    """Return True if the review gate is passed."""
    if review_verdict != "PASS":
        return False
    if review_score is not None and review_score < ROUND_POLICY["pass_threshold"]:
        return False
    return True


def fact_check_release_gate(fact_check_risk: str | None) -> str:
    """Return the release decision: 'proceed', 'checkpoint', or 'block'."""
    if fact_check_risk is None:
        return "block"
    if fact_check_risk == "low":
        return "proceed"
    return "checkpoint"


# ------------------------------------------------------------------
# Stage progression (mirrors workflow-spec.yaml preflight_steps + loop + post_pass_steps)
# ------------------------------------------------------------------

STAGE_TO_ACTOR: dict[str, str] = {
    "idea_received": "intent_clarifier",
    "intent_ready": "researcher",
    "research_ready": "planner",
    "brief_ready": "planner",
    "plan_ready": "writer",
    "draft_ready": "reviewer",
    "review_ready": "fact_checker",
    "fact_check_ready": "fact_checker",
    "final_ready": "finalizer",
}


def get_actor_for_stage(stage: str) -> str | None:
    """Return the actor name for a given stage."""
    return STAGE_TO_ACTOR.get(stage)


def get_required_artifacts(actor_name: str) -> list[str]:
    """Return the list of artifact types the given actor is expected to produce."""
    mapping: dict[str, list[str]] = {
        "intent_clarifier": ["intent"],
        "researcher": ["research"],
        "planner": ["brief", "plan", "contract"],
        "contract_validator": ["plan_validation"],
        "writer": ["draft"],
        "reviewer": ["review"],
        "fact_checker": ["fact_check"],
        "finalizer": ["final"],
    }
    return mapping.get(actor_name, [])


# ------------------------------------------------------------------
# Human checkpoint stages
# ------------------------------------------------------------------

HUMAN_CHECKPOINT_STAGES: set[str] = {
    "intent_ready",
    "plan_ready",
    "review_ready",
    "fact_check_ready",
}


def is_human_checkpoint_stage(stage: str) -> bool:
    """Return True if the stage requires human confirmation before proceeding."""
    return stage in HUMAN_CHECKPOINT_STAGES
