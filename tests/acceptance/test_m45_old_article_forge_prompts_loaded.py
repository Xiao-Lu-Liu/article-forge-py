# justification:
#   reason: "initial acceptance test skeleton for M45-T008"
#   design_id: "M45-T008"
#   is_design_change: false
"""Acceptance test for M45-T008: old article forge prompts are loaded for agents.

Verifies that agent prompts are loaded directly from the old article-forge
markdown files, not hard-coded in Python.

test_id: M45-T008
public_entrypoint: app.storage.prompt_store.get_agent_prompt
"""

import os


def test_old_article_forge_prompts_are_loaded_for_agents():
    """get_agent_prompt 必须从旧版 markdown 文件加载内容。

    Observable behavior:
    - get_agent_prompt returns non-empty string for each actor
    - prompt content includes role-specific keywords from old agent markdown
    - prompts are loaded from article-forge/*.md files, not hard-coded

    This test must NOT:
    - use hard-coded prompt strings
    - modify loaded prompts at runtime
    """
    # Set the source directory to the old article-forge if not already set
    old_forge_path = os.environ.get("AFPY_OLD_ARTICLE_FORGE_DIR", "")

    # If not set via env, verify sibling directory works
    if not old_forge_path:
        # Try to find sibling article-forge
        import app.storage.prompt_store as ps
        source_dir = ps._SOURCE_DIR
        assert source_dir.exists(), f"article-forge directory not found: {source_dir}"

    from app.storage.prompt_store import get_agent_prompt, reload_prompts

    # Reload to ensure we read from disk
    reload_prompts()

    # Test all known actors
    actors = [
        "intent_clarifier",
        "researcher",
        "planner",
        "writer",
        "reviewer",
        "fact_checker",
    ]

    for actor in actors:
        prompt = get_agent_prompt(actor)
        assert prompt is not None, f"Prompt for {actor} should not be None"
        assert len(prompt) > 100, f"Prompt for {actor} is too short ({len(prompt)} chars)"

        # Check for role-specific keywords
        if actor == "intent_clarifier":
            assert "Intent Clarifier" in prompt or "意图澄清" in prompt
        elif actor == "researcher":
            assert "Researcher" in prompt or "研究" in prompt
        elif actor == "planner":
            assert "Planner" in prompt or "计划" in prompt
        elif actor == "writer":
            assert "Writer" in prompt or "写作" in prompt
        elif actor == "reviewer":
            assert "Reviewer" in prompt or "评审" in prompt
        elif actor == "fact_checker":
            assert "Fact" in prompt or "事实核验" in prompt
