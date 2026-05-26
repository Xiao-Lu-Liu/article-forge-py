"""Unit tests for concrete tool implementations."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.runtime.workspace_manager import WorkspaceManager
from app.tools.base import ApprovalRequiredError, ToolExecutionError
from app.tools.fs_read import FsReadTool
from app.tools.fs_write import FsWriteTool
from app.tools.human_input import HumanInputTool
from app.tools.web_search import WebSearchTool


class TestFsReadTool:
    """Pin: FsReadTool reads allowed paths and blocks out-of-bounds paths."""

    def test_reads_existing_file(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        tool = FsReadTool(wm)
        (tmp_path / "hello.txt").write_text("world", encoding="utf-8")

        result = tool.execute({"path": "hello.txt"})
        assert result.content == "world"
        assert result.error is None

    def test_missing_file_returns_non_fatal_hint(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        tool = FsReadTool(wm)
        result = tool.execute({"path": "missing.txt"})
        assert "FILE_NOT_FOUND:" in result.content
        assert "continue using available files" in result.content

    def test_blocks_directory_traversal(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path / "workspace")
        tool = FsReadTool(wm)
        with pytest.raises(ToolExecutionError, match="outside"):
            tool.execute({"path": "../../secret.txt"})

    def test_requires_path_argument(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        tool = FsReadTool(wm)
        with pytest.raises(ToolExecutionError, match="requires a 'path' argument"):
            tool.execute({})


class TestFsWriteTool:
    """Pin: FsWriteTool raises ApprovalRequiredError before any write."""

    def test_raises_approval_required_before_mutation(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        tool = FsWriteTool(wm)

        with pytest.raises(ApprovalRequiredError) as exc_info:
            tool.execute({"path": "output.txt", "content": "data"})

        assert exc_info.value.scope == "fs_write"
        assert "output.txt" in exc_info.value.title
        assert "output.txt" in exc_info.value.payload["path"]
        assert exc_info.value.payload["content"] == "data"
        assert exc_info.value.payload["content_preview"] == "data"
        # Most importantly: the file must NOT have been created yet.
        assert not (tmp_path / "output.txt").exists()

    def test_blocks_out_of_bounds_write(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path / "workspace")
        tool = FsWriteTool(wm)

        # Path validation happens BEFORE ApprovalRequiredError, so a bad path
        # should raise ToolExecutionError, not ApprovalRequiredError.
        with pytest.raises(ToolExecutionError, match="outside"):
            tool.execute({"path": "../../evil.txt", "content": "x"})

    def test_execute_approved_performs_write(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        tool = FsWriteTool(wm)

        result = tool.execute_approved({"path": "output.txt", "content": "hello"})
        assert "written successfully" in result.content
        assert (tmp_path / "output.txt").read_text(encoding="utf-8") == "hello"

    def test_execute_approved_creates_parent_dirs(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        tool = FsWriteTool(wm)

        tool.execute_approved({"path": "a/b/c.txt", "content": "nested"})
        assert (tmp_path / "a" / "b" / "c.txt").read_text(encoding="utf-8") == "nested"


class TestHumanInputTool:
    """Pin: HumanInputTool returns a wait-indicator result."""

    def test_returns_wait_message(self) -> None:
        tool = HumanInputTool()
        result = tool.execute({"prompt": "Please confirm the plan."})
        assert "Waiting for human input" in result.content
        assert "Please confirm the plan." in result.content

    def test_default_prompt(self) -> None:
        tool = HumanInputTool()
        result = tool.execute({})
        assert "Waiting for human input" in result.content


class TestWebSearchTool:
    """Pin: WebSearchTool performs online parsing and returns source links."""

    def test_returns_structured_sources_from_duckduckgo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AFPY_WEB_SEARCH_BACKEND", "duckduckgo")
        monkeypatch.setattr(WebSearchTool, "_search_brave", lambda self, q, t: [])
        monkeypatch.setattr(
            WebSearchTool,
            "_search_duckduckgo",
            lambda self, q, t: [
                type("H", (), {"title": "Result A", "url": "https://example.com/a", "snippet": "Snippet A"})(),
                type("H", (), {"title": "Python Docs", "url": "https://docs.python.org/3/", "snippet": "Official docs"})(),
            ],
        )
        tool = WebSearchTool()
        result = tool.execute({"query": "python"})
        assert "WEB_SEARCH_OK" in result.content
        assert '"result_count": 2' in result.content
        assert "Sources:" in result.content
        assert "[Result A](https://example.com/a)" in result.content

    def test_domain_filtering(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AFPY_WEB_SEARCH_BACKEND", "duckduckgo")
        monkeypatch.setattr(WebSearchTool, "_search_brave", lambda self, q, t: [])
        monkeypatch.setattr(
            WebSearchTool,
            "_search_duckduckgo",
            lambda self, q, t: [
                type("H", (), {"title": "Result A", "url": "https://example.com/a", "snippet": None})(),
                type("H", (), {"title": "Python Docs", "url": "https://docs.python.org/3/", "snippet": None})(),
            ],
        )
        tool = WebSearchTool()
        result = tool.execute({"query": "python", "allowed_domains": ["docs.python.org"]})
        assert "[Python Docs](https://docs.python.org/3/)" in result.content
        assert "[Result A](https://example.com/a)" not in result.content

    def test_rejects_conflicting_filters(self) -> None:
        tool = WebSearchTool()
        with pytest.raises(ToolExecutionError, match="cannot specify both"):
            tool.execute(
                {
                    "query": "python",
                    "allowed_domains": ["python.org"],
                    "blocked_domains": ["example.com"],
                }
            )

    def test_auto_backend_defaults_to_duckduckgo_for_kimi_base_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("AFPY_WEB_SEARCH_BACKEND", raising=False)
        monkeypatch.setattr(
            "app.tools.web_search.get_provider_config",
            lambda: {
                "provider": "openai",
                "base_url": "https://api.moonshot.ai/v1",
                "api_key": "",
                "model": "kimi-k2.6",
                "timeout_seconds": "180",
                "timeout_connect_seconds": "",
                "timeout_read_seconds": "",
                "timeout_write_seconds": "",
                "timeout_pool_seconds": "",
                "max_retries": "1",
                "stream_enabled": "true",
                "retry_backoff_seconds": "1",
            },
        )
        tool = WebSearchTool()
        assert tool._resolve_backend() == "duckduckgo"

    def test_returns_unavailable_instead_of_raising_when_all_backends_fail(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AFPY_WEB_SEARCH_BACKEND", "duckduckgo")
        monkeypatch.setattr(WebSearchTool, "_search_brave", lambda self, q, t: [])
        monkeypatch.setattr(
            WebSearchTool,
            "_search_duckduckgo",
            lambda self, q, t: (_ for _ in ()).throw(ToolExecutionError("network down")),
        )
        tool = WebSearchTool()
        result = tool.execute({"query": "python"})
        assert "WEB_SEARCH_UNAVAILABLE" in result.content

    def test_kimi_formula_encrypted_payload_returns_no_hits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AFPY_WEB_SEARCH_BACKEND", "kimi_formula")
        monkeypatch.setenv("AFPY_LLM_API_KEY", "k-test")
        monkeypatch.setenv("AFPY_LLM_BASE_URL", "https://api.moonshot.cn/v1")
        monkeypatch.setattr(
            WebSearchTool,
            "_search_kimi_formula",
            lambda self, q, t: [],
        )
        monkeypatch.setattr(WebSearchTool, "_search_brave", lambda self, q, t: [])
        monkeypatch.setattr(
            WebSearchTool,
            "_search_duckduckgo",
            lambda self, q, t: (_ for _ in ()).throw(ToolExecutionError("network down")),
        )
        tool = WebSearchTool()
        result = tool.execute({"query": "agent self-learning"})
        assert "WEB_SEARCH_UNAVAILABLE" in result.content

    def test_tofu_backend_uses_tofu_results(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AFPY_WEB_SEARCH_BACKEND", "tofu_search")
        monkeypatch.setattr(
            WebSearchTool,
            "_search_tofu",
            lambda self, q, t: [
                type("H", (), {"title": "Repo", "url": "https://github.com/rangehow/tofu-search", "snippet": "desc"})(),
            ],
        )
        tool = WebSearchTool()
        result = tool.execute({"query": "tofu-search"})
        assert '"backend_used": "tofu_search"' in result.content
        assert "[Repo](https://github.com/rangehow/tofu-search)" in result.content

    def test_resolve_duckduckgo_redirect_url(self) -> None:
        tool = WebSearchTool()
        url = (
            "https://duckduckgo.com/l/?uddg="
            "https%3A%2F%2Fgithub.com%2FMineDojo%2FVoyager&rut=abc"
        )
        resolved = tool._resolve_duckduckgo_result_url(url)
        assert resolved == "https://github.com/MineDojo/Voyager"
