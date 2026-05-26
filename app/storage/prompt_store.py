"""Prompt store: loads agent prompts directly from old article-forge markdown files.

This module provides the raw prompt text for each article workflow actor,
sourced directly from the markdown files in the old article-forge directory.
These texts are loaded at startup and cached in memory for the lifetime
of the process.

The source directory is determined at module load time. For development,
it defaults to the sibling article-forge directory. In production, set the
AFPY_OLD_ARTICLE_FORGE_DIR environment variable to the path of the old repo.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from app.workflows.article.artifact_paths import artifact_relative_path
from app.workflows.article.spec import ACTORS


# ------------------------------------------------------------------
# Source directory resolution
# ------------------------------------------------------------------

def _resolve_source_dir() -> Path:
    """Resolve the directory containing the old article-forge markdown files."""
    env_path = os.environ.get("AFPY_OLD_ARTICLE_FORGE_DIR", "")
    if env_path:
        return Path(env_path)

    # Default: sibling article-forge directory next to article-forge-py.
    return Path(__file__).resolve().parents[3] / "article-forge"


_SOURCE_DIR = _resolve_source_dir()


# ------------------------------------------------------------------
# Prompt loading
# ------------------------------------------------------------------

# In-memory cache: agent_name -> raw markdown content.
_PROMPT_CACHE: dict[str, str] = {}


def _load_prompt_file(agent_name: str) -> str | None:
    """Load and cache a single agent prompt file.

    Returns the raw markdown content, or None if the file does not exist.
    """
    if agent_name in _PROMPT_CACHE:
        return _PROMPT_CACHE[agent_name]

    actor_spec = ACTORS.get(agent_name)
    if actor_spec is None:
        return None

    prompt_file = actor_spec.prompt_file
    file_path = _SOURCE_DIR / prompt_file

    if not file_path.exists():
        return None

    content = file_path.read_text(encoding="utf-8")
    _PROMPT_CACHE[agent_name] = content
    return content


def get_agent_prompt(agent_name: str) -> str | None:
    """Return the raw prompt markdown for the given agent.

    The content is sourced directly from the old article-forge markdown file
    specified in the actor spec. Returns None if the file does not exist.
    """
    return _load_prompt_file(agent_name)


def get_all_prompts() -> dict[str, str]:
    """Return all available agent prompts as a dict of agent_name -> content.

    Only returns prompts for agents whose markdown files exist on disk.
    """
    result = {}
    for agent_name in ACTORS:
        prompt = get_agent_prompt(agent_name)
        if prompt is not None:
            result[agent_name] = prompt
    return result


def is_prompt_available(agent_name: str) -> bool:
    """Return True if the prompt file for this agent exists on disk."""
    return get_agent_prompt(agent_name) is not None


def reload_prompts() -> None:
    """Clear the cache and reload all prompts from disk.

    Useful during development when the source files are being edited.
    """
    _PROMPT_CACHE.clear()


# ------------------------------------------------------------------
# Prompt injection helpers
# ------------------------------------------------------------------

def inject_article_context(
    prompt: str,
    *,
    slug: str,
    raw_idea: str,
    target_reader: str | None = None,
    article_type: str | None = None,
    source_materials: str | None = None,
    constraints: str | None = None,
    round: int | None = None,
) -> str:
    """Inject article-specific context into a prompt template.

    This replaces placeholders in the raw markdown with concrete values
    from the ArticleWorkflowInput.
    """
    replacements: dict[str, str] = {
        "{article_slug}": slug,
        "[article]": slug,
        "{raw_idea}": raw_idea,
        "{target_reader}": target_reader or "未指定",
        "{article_type}": article_type or "未指定",
        "{source_materials}": source_materials or "无",
        "{constraints}": constraints or "无",
    }

    if round is not None:
        replacements["{round}"] = str(round)
        replacements["vN"] = f"v{round}"
        replacements["v{n}"] = f"v{round}"
        replacements["[N]"] = str(round)
        replacements["第 N 轮"] = f"第 {round} 轮"

    result = prompt
    for placeholder, value in replacements.items():
        result = result.replace(placeholder, value)

    return result


def build_fs_write_tool_call(
    slug: str,
    artifact_type: str,
    content: str,
    round: int | None = None,
) -> dict[str, Any]:
    """Build a fs_write tool call dict for the orchestrator to inject.

    This is used when the orchestrator needs to simulate a tool call
    from the agent to write an artifact file.
    """
    relative_path = artifact_relative_path(slug, artifact_type, round)

    return {
        "tool_name": "fs_write",
        "arguments": {
            "path": relative_path,
            "content": content,
        },
    }
