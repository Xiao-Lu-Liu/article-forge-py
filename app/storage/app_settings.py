"""Application-level persisted settings."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


WorkflowContinuationMode = Literal["auto", "manual"]


def normalize_workflow_continuation_mode(value: str | None) -> WorkflowContinuationMode:
    """Return a supported workflow continuation mode."""
    normalized = (value or "").strip().lower()
    if normalized == "manual":
        return "manual"
    return "auto"


@dataclass
class AppSettings:
    """User-configurable application settings."""

    workflow_continuation_mode: WorkflowContinuationMode = "auto"

    def to_dict(self) -> dict[str, str]:
        return {
            "workflow_continuation_mode": self.workflow_continuation_mode,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AppSettings":
        return cls(
            workflow_continuation_mode=normalize_workflow_continuation_mode(
                str(data.get("workflow_continuation_mode", ""))
            )
        )


class AppSettingsStore:
    """Persist app settings under the runtime directory."""

    def __init__(self, base_dir: Path) -> None:
        self._path = base_dir / "settings.json"

    def load(self) -> AppSettings:
        if not self._path.exists():
            return AppSettings(
                workflow_continuation_mode=normalize_workflow_continuation_mode(
                    os.environ.get("AFPY_WORKFLOW_CONTINUATION_MODE")
                )
            )
        try:
            with self._path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return AppSettings()
            return AppSettings.from_dict(data)
        except (OSError, json.JSONDecodeError, TypeError):
            return AppSettings()

    def save(self, settings: AppSettings) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(settings.to_dict(), f, indent=2, ensure_ascii=False)
        tmp.replace(self._path)

