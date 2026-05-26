from __future__ import annotations

from app.storage.app_settings import AppSettings, AppSettingsStore


def test_app_settings_default_auto(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("AFPY_WORKFLOW_CONTINUATION_MODE", raising=False)

    settings = AppSettingsStore(tmp_path).load()

    assert settings.workflow_continuation_mode == "auto"


def test_app_settings_env_default_manual(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("AFPY_WORKFLOW_CONTINUATION_MODE", "manual")

    settings = AppSettingsStore(tmp_path).load()

    assert settings.workflow_continuation_mode == "manual"


def test_app_settings_saved_value_overrides_env_default(tmp_path, monkeypatch) -> None:
    store = AppSettingsStore(tmp_path)
    store.save(AppSettings(workflow_continuation_mode="manual"))
    monkeypatch.setenv("AFPY_WORKFLOW_CONTINUATION_MODE", "auto")

    settings = store.load()

    assert settings.workflow_continuation_mode == "manual"


def test_app_settings_invalid_mode_falls_back_to_auto(tmp_path) -> None:
    store = AppSettingsStore(tmp_path)
    store.save(AppSettings(workflow_continuation_mode="manual"))
    path = tmp_path / "settings.json"
    path.write_text('{"workflow_continuation_mode": "bad"}', encoding="utf-8")

    settings = store.load()

    assert settings.workflow_continuation_mode == "auto"

