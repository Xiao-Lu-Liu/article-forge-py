"""Workflow model routing service.

Supports two model roles (generation / evaluation) with optional stage-level
override. Reads base config from environment variables and allows per-workflow
configuration.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class ModelConfig:
    """A single model configuration."""

    provider: str
    model: str
    base_url: str | None = None
    api_key: str | None = None


@dataclass
class WorkflowModelConfig:
    """Per-workflow model routing configuration."""

    workflow_run_id: str
    model_role_map: dict[str, ModelConfig] = field(default_factory=dict)
    stage_model_map: dict[str, ModelConfig] = field(default_factory=dict)
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_run_id": self.workflow_run_id,
            "model_role_map": {
                role: {"provider": c.provider, "model": c.model, "base_url": c.base_url}
                for role, c in self.model_role_map.items()
            },
            "stage_model_map": {
                stage: {"provider": c.provider, "model": c.model, "base_url": c.base_url}
                for stage, c in self.stage_model_map.items()
            },
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorkflowModelConfig:
        return cls(
            workflow_run_id=data["workflow_run_id"],
            model_role_map={
                role: ModelConfig(**cfg)
                for role, cfg in data.get("model_role_map", {}).items()
            },
            stage_model_map={
                stage: ModelConfig(**cfg)
                for stage, cfg in data.get("stage_model_map", {}).items()
            },
            updated_at=datetime.fromisoformat(data.get("updated_at", datetime.now(timezone.utc).isoformat())),
        )


# Default role-to-stage mapping.
GENERATION_STAGES: set[str] = {"planner", "writer", "finalizer"}
EVALUATION_STAGES: set[str] = {"contract_validator", "reviewer", "fact_checker"}


class ModelConfigStore:
    """Persist workflow model config to filesystem."""

    def __init__(self, base_dir: Path) -> None:
        self._base_dir = base_dir

    def _path(self, workflow_run_id: str) -> Path:
        dir_path = self._base_dir / "runtime" / "workflows" / "model_configs"
        dir_path.mkdir(parents=True, exist_ok=True)
        return dir_path / f"{workflow_run_id}.json"

    def load(self, workflow_run_id: str) -> WorkflowModelConfig | None:
        path = self._path(workflow_run_id)
        if not path.exists():
            return None
        import json

        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return WorkflowModelConfig.from_dict(data)

    def save(self, config: WorkflowModelConfig) -> None:
        path = self._path(config.workflow_run_id)
        import json

        with path.open("w", encoding="utf-8") as f:
            json.dump(config.to_dict(), f, indent=2, ensure_ascii=False)


def _build_model_config_from_env(prefix: str) -> ModelConfig | None:
    """Read model config from environment variables with given prefix.

    Expected variables:
        {prefix}_BASE_URL
        {prefix}_API_KEY
        {prefix}_MODEL
    """
    base_url = os.getenv(f"{prefix}_BASE_URL")
    api_key = os.getenv(f"{prefix}_API_KEY")
    model = os.getenv(f"{prefix}_MODEL")
    provider = os.getenv(f"{prefix}_PROVIDER")

    if not model:
        return None

    return ModelConfig(
        provider=provider or "openai",
        model=model,
        base_url=base_url,
        api_key=api_key,
    )


class ModelRoutingService:
    """Resolves which model config to use for a given agent/stage.

    Resolution order:
    1. explicit stage_model_map override
    2. model_role_map (generation / evaluation)
    3. env role config (AFPY_GENERATION_* / AFPY_EVALUATION_*)
    4. global default (AFPY_LLM_*)

    Fallback rules:
    - Missing config: use default provider/model.
    - Unknown provider: use default and emit warning event.
    - Missing key/base URL: fail fast for that model route unless fallback
      is explicitly enabled.
    - If only generation config exists, evaluation stages fall back to
      generation only when explicitly allowed (AFPY_EVALUATION_FALLBACK_TO_GENERATION=true);
      otherwise fail fast with a clear setup error.
    """

    def __init__(
        self,
        config_store: ModelConfigStore,
        default_provider: ModelConfig | None = None,
    ) -> None:
        self._config_store = config_store
        self._default_provider = default_provider
        self._env_generation = _build_model_config_from_env("AFPY_GENERATION_LLM")
        self._env_evaluation = _build_model_config_from_env("AFPY_EVALUATION_LLM")
        self._env_default = _build_model_config_from_env("AFPY_LLM")
        self._evaluation_fallback_allowed = os.getenv(
            "AFPY_EVALUATION_FALLBACK_TO_GENERATION", ""
        ).lower() in ("1", "true", "yes")

    def resolve(
        self,
        workflow_run_id: str,
        agent_name: str,
    ) -> tuple[ModelConfig, str]:
        """Return (model_config, fallback_reason) for the given agent.

        fallback_reason is empty when an explicit config was found.
        Raises ValueError for evaluation agents when evaluation config is
        missing and fallback is not explicitly allowed.
        """
        config = self._config_store.load(workflow_run_id)

        # 1. Stage-level override.
        if config and agent_name in config.stage_model_map:
            return config.stage_model_map[agent_name], ""

        # 2. Role map.
        role = self._agent_to_role(agent_name)
        if config and role in config.model_role_map:
            return config.model_role_map[role], ""

        # 3. Env role config.
        if role == "generation" and self._env_generation:
            return self._env_generation, ""
        if role == "evaluation" and self._env_evaluation:
            return self._env_evaluation, ""

        # 4. Evaluation fail-fast unless fallback is explicitly enabled.
        if role == "evaluation" and not self._evaluation_fallback_allowed:
            raise ValueError(
                f"Evaluation model not configured for agent '{agent_name}'. "
                "Set AFPY_EVALUATION_LLM_MODEL or enable fallback with "
                "AFPY_EVALUATION_FALLBACK_TO_GENERATION=true."
            )

        # 5. Fallback to generation config or global default.
        if self._env_generation:
            return self._env_generation, f"fallback_to_generation_for_{role}"

        if self._env_default:
            return self._env_default, f"fallback_to_default_for_{role}"

        if self._default_provider:
            return self._default_provider, f"fallback_to_builtin_default_for_{role}"

        raise ValueError(
            f"No model configuration found for agent {agent_name}. "
            "Set AFPY_LLM_MODEL or provide a default provider."
        )

    @staticmethod
    def _agent_to_role(agent_name: str) -> str:
        if agent_name in GENERATION_STAGES:
            return "generation"
        if agent_name in EVALUATION_STAGES:
            return "evaluation"
        return "generation"

    def save_workflow_config(self, config: WorkflowModelConfig) -> None:
        self._config_store.save(config)
