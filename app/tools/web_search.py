"""Web search tool with real network backends.

Design goals:
- Keep the stable `web_search` interface used by runtime/tool router.
- Provide a real online search path similar to assistant-style tooling.
- Return structured, source-rich content so downstream agents can cite URLs.
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

import httpx
from app.tools.base import ToolExecutionError, ToolResult
from app.llm.openai_compatible import get_provider_config


@dataclass
class SearchHit:
    title: str
    url: str
    snippet: str | None = None


class _DuckDuckGoHtmlParser(HTMLParser):
    """Extract result titles/links/snippets from DuckDuckGo HTML pages."""

    def __init__(self) -> None:
        super().__init__()
        self.hits: list[SearchHit] = []
        self._current_url: str | None = None
        self._in_title = False
        self._in_snippet = False
        self._title_buf: list[str] = []
        self._snippet_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        cls = attr.get("class", "") or ""
        if tag == "a" and "result__a" in cls:
            href = attr.get("href")
            if href:
                self._current_url = href
                self._in_title = True
                self._title_buf = []
        if tag in ("a", "div", "span") and "result__snippet" in cls:
            self._in_snippet = True
            self._snippet_buf = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_buf.append(data)
        if self._in_snippet:
            self._snippet_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
            title = "".join(self._title_buf).strip()
            url = (self._current_url or "").strip()
            snippet = "".join(self._snippet_buf).strip() or None
            if title and url:
                self.hits.append(SearchHit(title=title, url=url, snippet=snippet))
            self._current_url = None
            self._title_buf = []
            self._snippet_buf = []
        if self._in_snippet and tag in ("a", "div", "span"):
            self._in_snippet = False


class WebSearchTool:
    """Online web search capability with Brave and DuckDuckGo backends."""

    name = "web_search"

    def execute(self, args: dict[str, Any]) -> ToolResult:
        """Run a live web search and return structured results with sources."""
        query = str(args.get("query", "")).strip()
        if len(query) < 2:
            raise ToolExecutionError("web_search requires a non-empty 'query' with at least 2 chars.")
        allowed_domains = self._to_domain_list(args.get("allowed_domains"))
        blocked_domains = self._to_domain_list(args.get("blocked_domains"))
        if allowed_domains and blocked_domains:
            raise ToolExecutionError(
                "web_search cannot specify both 'allowed_domains' and 'blocked_domains'."
            )

        timeout = float(os.getenv("AFPY_WEB_SEARCH_TIMEOUT_SECONDS", "15"))
        max_results = int(os.getenv("AFPY_WEB_SEARCH_MAX_RESULTS", "5"))
        max_results = max(1, min(max_results, 10))

        backend = self._resolve_backend()
        hits: list[SearchHit] = []
        backend_used = backend or "duckduckgo"
        backend_errors: list[str] = []
        if backend == "kimi_builtin":
            hits = self._search_kimi_builtin(query, timeout)
            if not hits:
                hits = self._search_kimi_formula(query, timeout)
            if hits:
                backend_used = "kimi_builtin"
        elif backend == "kimi_formula":
            hits = self._search_kimi_formula(query, timeout)
            if hits:
                backend_used = "kimi_formula"
        elif backend == "brave":
            hits = self._search_brave(query, timeout)
            backend_used = "brave" if hits else "unavailable"
            if not hits:
                backend_errors.append("brave:no_results_or_request_failed")
        elif backend == "tofu_search":
            hits = self._search_tofu(query, timeout)
            backend_used = "tofu_search" if hits else "unavailable"
            if not hits:
                backend_errors.append("tofu_search:no_results_or_not_installed")
        elif backend in ("duckduckgo", "ddg", ""):
            try:
                hits = self._search_duckduckgo(query, timeout)
                backend_used = "duckduckgo"
            except ToolExecutionError as exc:
                backend_errors.append(f"duckduckgo:{exc}")
                hits = []
                backend_used = "unavailable"
        else:
            backend_errors.append(f"backend:unsupported:{backend}")
            backend_used = "unavailable"

        if not hits and backend in ("kimi_builtin", "kimi_formula", "tofu_search"):
            if backend in ("kimi_builtin", "kimi_formula"):
                backend_errors.append("kimi:returned_encrypted_or_no_results")
            elif backend == "tofu_search":
                backend_errors.append("tofu_search:fallback_to_duckduckgo")
            try:
                hits = self._search_duckduckgo(query, timeout)
                backend_used = "duckduckgo"
            except ToolExecutionError as exc:
                backend_errors.append(f"duckduckgo:{exc}")
                hits = []
                backend_used = "unavailable"
        hits = self._filter_domains(hits, allowed_domains=allowed_domains, blocked_domains=blocked_domains)
        hits = hits[:max_results]

        payload = {
            "query": query,
            "backend_used": backend_used,
            "backend_errors": backend_errors,
            "result_count": len(hits),
            "results": [
                {"title": h.title, "url": h.url, "snippet": h.snippet}
                for h in hits
            ],
        }
        sources_lines = [
            f"- [{h.title}]({h.url})" for h in hits if h.title and h.url
        ]
        reminder = (
            "REMINDER: You MUST include the Sources links above in your response."
            if sources_lines
            else (
                "WEB_SEARCH_UNAVAILABLE: No backend returned usable results. "
                "Mark evidence gaps explicitly and continue with available local/context sources."
            )
        )
        content = (
            f"WEB_SEARCH_OK\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n\n"
            "Sources:\n"
            f"{chr(10).join(sources_lines) if sources_lines else '- (none)'}\n\n"
            f"{reminder}"
        )
        return ToolResult(content=content)

    def _resolve_backend(self) -> str:
        """Resolve web-search backend with explicit override first, then auto-detect.

        Priority:
        1) AFPY_WEB_SEARCH_BACKEND explicit value (manual override)
        2) infer from AFPY_LLM_PROVIDER / AFPY_LLM_BASE_URL
        """
        explicit = os.getenv("AFPY_WEB_SEARCH_BACKEND", "").strip().lower()
        if explicit:
            return explicit

        provider_cfg = get_provider_config()
        provider = provider_cfg.get("provider", "").strip().lower()
        base_url = provider_cfg.get("base_url", "").strip().lower()

        # Default to duckduckgo to avoid mandatory API keys/card-binding.
        # Explicitly set AFPY_WEB_SEARCH_BACKEND=kimi_builtin|kimi_formula|brave to override.
        if provider in {"kimi", "moonshot"}:
            return "duckduckgo"
        if "moonshot" in base_url or "kimi" in base_url:
            return "duckduckgo"
        # openai/minimax/others also default to duckduckgo
        return "duckduckgo"

    def _extract_markdown_links(self, text: str) -> list[SearchHit]:
        link_pattern = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
        hits: list[SearchHit] = []
        for match in link_pattern.finditer(text or ""):
            title = match.group(1).strip()
            url = match.group(2).strip()
            if title and url:
                hits.append(SearchHit(title=title, url=url, snippet=None))
        return hits

    def _search_kimi_builtin(self, query: str, timeout: float) -> list[SearchHit]:
        """Use Kimi builtin tool `$web_search` through chat/completions."""
        cfg = get_provider_config()
        base_url = cfg.get("base_url", "https://api.moonshot.ai/v1").rstrip("/")
        api_key = cfg.get("api_key", "").strip()
        model = cfg.get("model", "kimi-k2.6")
        if not api_key:
            return []

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "article-forge-web-search/1.0",
        }
        tools = [{"type": "builtin_function", "function": {"name": "$web_search"}}]
        messages: list[dict[str, Any]] = [
            {
                "role": "user",
                "content": (
                    "Search the web for the latest reliable information about: "
                    f"{query}. Return concise findings and include source links."
                ),
            }
        ]
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "stream": False,
            "thinking": {"type": "disabled"},
        }
        try:
            with self._build_httpx_client(timeout) as client:
                resp = client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
                if resp.status_code != 200:
                    return []
                data = resp.json()
        except (httpx.HTTPError, ValueError):
            return []

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message", {}) if isinstance(choice, dict) else {}
        finish_reason = choice.get("finish_reason")
        tool_calls = message.get("tool_calls") if isinstance(message, dict) else None

        # If model already returned final text, extract links directly.
        if finish_reason == "stop":
            content = str(message.get("content", ""))
            if self._is_unusable_encrypted_payload(content):
                return []
            return self._extract_markdown_links(content)

        if finish_reason != "tool_calls" or not isinstance(tool_calls, list) or not tool_calls:
            return []

        # Execute tool calls per official flow: append assistant tool_calls and
        # return each tool_call.function.arguments as tool message content.
        messages.append(
            {
                "role": "assistant",
                "content": message.get("content", ""),
                "tool_calls": tool_calls,
            }
        )
        for call in tool_calls:
            call_id = str(call.get("id", "")).strip()
            fn = call.get("function", {}) if isinstance(call, dict) else {}
            fn_name = str(fn.get("name", "")).strip()
            fn_args = str(fn.get("arguments", "")).strip()
            if fn_name == "$web_search" and call_id:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": fn_name,
                        "content": fn_args,
                    }
                )

        payload["messages"] = messages
        try:
            with self._build_httpx_client(timeout) as client:
                resp2 = client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
                if resp2.status_code != 200:
                    return []
                data2 = resp2.json()
        except (httpx.HTTPError, ValueError):
            return []

        choice2 = (data2.get("choices") or [{}])[0]
        msg2 = choice2.get("message", {}) if isinstance(choice2, dict) else {}
        final_content = str(msg2.get("content", ""))
        if self._is_unusable_encrypted_payload(final_content):
            return []
        return self._extract_markdown_links(final_content)

    @staticmethod
    def _to_domain_list(value: Any) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ToolExecutionError("allowed_domains/blocked_domains must be arrays of domain strings.")
        out: list[str] = []
        for item in value:
            domain = str(item).strip().lower()
            if domain:
                out.append(domain)
        return out

    @staticmethod
    def _domain(url: str) -> str:
        parsed = urllib.parse.urlparse(url)
        return parsed.netloc.lower()

    def _filter_domains(
        self,
        hits: list[SearchHit],
        *,
        allowed_domains: list[str],
        blocked_domains: list[str],
    ) -> list[SearchHit]:
        def is_allowed(url: str) -> bool:
            domain = self._domain(url)
            if allowed_domains and not any(domain == d or domain.endswith(f".{d}") for d in allowed_domains):
                return False
            if blocked_domains and any(domain == d or domain.endswith(f".{d}") for d in blocked_domains):
                return False
            return True

        return [h for h in hits if is_allowed(h.url)]

    def _search_brave(self, query: str, timeout: float) -> list[SearchHit]:
        api_key = os.getenv("AFPY_WEB_SEARCH_BRAVE_API_KEY", "").strip()
        if not api_key:
            return []
        params = {"q": query, "count": "8"}
        headers = {
                "Accept": "application/json",
                "X-Subscription-Token": api_key,
                "User-Agent": "article-forge-web-search/1.0",
            }
        try:
            with self._build_httpx_client(timeout) as client:
                resp = client.get(
                    "https://api.search.brave.com/res/v1/web/search",
                    params=params,
                    headers=headers,
                )
                if resp.status_code != 200:
                    return []
                data = resp.json()
        except (httpx.HTTPError, ValueError):
            return []
        results = data.get("web", {}).get("results", [])
        hits: list[SearchHit] = []
        for item in results:
            title = str(item.get("title", "")).strip()
            url = str(item.get("url", "")).strip()
            desc = str(item.get("description", "")).strip() or None
            if title and url:
                hits.append(SearchHit(title=title, url=url, snippet=desc))
        return hits

    def _search_tofu(self, query: str, timeout: float) -> list[SearchHit]:
        """Use optional tofu-search package for multi-engine retrieval."""
        try:
            from tofu_search import configure, search  # type: ignore
        except Exception:
            return []
        try:
            configure(
                fetch_timeout=int(timeout),
                filter_enabled=False,
            )
            results = search(query)
        except Exception:
            return []
        hits: list[SearchHit] = []
        if not isinstance(results, list):
            return hits
        for item in results:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "")).strip()
            url = str(item.get("url", "")).strip()
            snippet = str(item.get("snippet", "")).strip() or None
            if title and url and re.match(r"^https?://", url):
                hits.append(SearchHit(title=title, url=url, snippet=snippet))
        return hits

    def _search_duckduckgo(self, query: str, timeout: float) -> list[SearchHit]:
        params = {"q": query, "kl": "us-en"}
        headers = {"User-Agent": "article-forge-web-search/1.0"}
        try:
            with self._build_httpx_client(timeout) as client:
                resp = client.get("https://html.duckduckgo.com/html/", params=params, headers=headers)
                if resp.status_code != 200:
                    raise ToolExecutionError(
                        f"web_search duckduckgo failed with status {resp.status_code}"
                    )
                html = resp.text
        except httpx.HTTPError:
            raise ToolExecutionError("web_search network request failed for all backends.")
        parser = _DuckDuckGoHtmlParser()
        parser.feed(html)
        hits = []
        for hit in parser.hits:
            resolved = self._resolve_duckduckgo_result_url(hit.url)
            if not resolved:
                continue
            hits.append(SearchHit(title=hit.title, url=resolved, snippet=hit.snippet))
        return hits

    @staticmethod
    def _resolve_duckduckgo_result_url(url: str) -> str | None:
        candidate = (url or "").strip()
        if not candidate:
            return None
        if candidate.startswith("//"):
            candidate = f"https:{candidate}"
        if re.match(r"^https?://", candidate):
            parsed = urllib.parse.urlparse(candidate)
            if parsed.netloc.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
                query = urllib.parse.parse_qs(parsed.query)
                uddg = query.get("uddg", [])
                if uddg:
                    target = urllib.parse.unquote(uddg[0]).strip()
                    if re.match(r"^https?://", target):
                        return target
                    return None
            return candidate
        return None

    def _search_kimi_formula(self, query: str, timeout: float) -> list[SearchHit]:
        """Call Kimi official Formula web-search and normalize results.

        This follows Moonshot Formula API shape:
        POST /formulas/moonshot/web-search:latest/fibers
        body: {"name":"web_search","arguments":"{\"query\":\"...\"}"}
        """
        base_url = os.getenv("MOONSHOT_BASE_URL", os.getenv("AFPY_LLM_BASE_URL", "https://api.moonshot.ai/v1")).rstrip("/")
        api_key = os.getenv("MOONSHOT_API_KEY", os.getenv("AFPY_LLM_API_KEY", "")).strip()
        if not api_key:
            return []
        formula_uri = os.getenv("AFPY_WEB_SEARCH_KIMI_FORMULA_URI", "moonshot/web-search:latest")
        url = f"{base_url}/formulas/{formula_uri}/fibers"
        headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "article-forge-web-search/1.0",
            }
        body = {
            "name": "web_search",
            "arguments": json.dumps({"query": query}, ensure_ascii=False),
        }
        try:
            with self._build_httpx_client(timeout) as client:
                resp = client.post(url, headers=headers, json=body)
                if resp.status_code != 200:
                    return []
                payload = resp.json()
        except (httpx.HTTPError, ValueError):
            return []

        # Best effort: parse either plain output or encrypted output text.
        output_text = ""
        if isinstance(payload, dict):
            encrypted_output = payload.get("context", {}).get("encrypted_output")
            output_text = str(
                payload.get("output")
                or payload.get("context", {}).get("output")
                or encrypted_output
                or ""
            )
        if not output_text:
            return []
        if self._is_unusable_encrypted_payload(output_text):
            return []

        # Try to extract markdown-like links from output: [title](url)
        link_pattern = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
        hits: list[SearchHit] = []
        for match in link_pattern.finditer(output_text):
            title = match.group(1).strip()
            url = match.group(2).strip()
            if title and url:
                hits.append(SearchHit(title=title, url=url, snippet=None))
        return hits

    @staticmethod
    def _is_unusable_encrypted_payload(text: str) -> bool:
        lowered = text.lower()
        if "encrypted_output" in lowered:
            return True
        if ("加密" in text or "密文" in text or "encrypted" in lowered) and "http" not in lowered:
            return True
        return False
    def _build_httpx_client(self, timeout: float) -> httpx.Client:
        ca_bundle = os.getenv("AFPY_WEB_SEARCH_CA_BUNDLE", "").strip() or None
        verify: str | bool = ca_bundle if ca_bundle else True
        return httpx.Client(timeout=timeout, verify=verify, follow_redirects=True)
