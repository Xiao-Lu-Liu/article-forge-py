"""Settings page for Streamlit UI.

Allows users to configure runtime settings and view LLM provider configuration status.
"""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from app.llm.openai_compatible import get_provider_config
from app.storage.app_settings import AppSettingsStore
from app.tools.web_search import WebSearchTool


def render():
    """Render the settings page."""
    st.header("设置")
    current_base = os.environ.get("AFPY_RUNTIME_BASE", "runtime")
    app_settings_store = AppSettingsStore(Path(current_base))
    app_settings = app_settings_store.load()

    # ------------------------------------------------------------------
    # LLM Provider settings
    # ------------------------------------------------------------------
    st.subheader("大模型提供方")

    config = get_provider_config()
    provider = config["provider"]
    base_url = config["base_url"]
    model = config["model"]
    timeout_seconds = config["timeout_seconds"]
    timeout_connect_seconds = config["timeout_connect_seconds"] or timeout_seconds
    timeout_read_seconds = config["timeout_read_seconds"] or timeout_seconds
    timeout_write_seconds = config["timeout_write_seconds"] or timeout_seconds
    timeout_pool_seconds = config["timeout_pool_seconds"] or timeout_seconds
    max_retries = config["max_retries"]
    stream_enabled = config["stream_enabled"]
    retry_backoff_seconds = config["retry_backoff_seconds"]

    col1, col2 = st.columns(2)
    with col1:
        st.text_input("提供方", value=provider, disabled=True)
        st.text_input("接口地址", value=base_url, disabled=True)
    with col2:
        st.text_input("模型", value=model, disabled=True)
        st.text_input("是否启用流式输出", value=stream_enabled, disabled=True)

    st.caption(
        "超时策略："
        f"default={timeout_seconds}s, connect={timeout_connect_seconds}s, "
        f"read={timeout_read_seconds}s, write={timeout_write_seconds}s, "
        f"pool={timeout_pool_seconds}s; "
        f"retries={max_retries}, retry_backoff={retry_backoff_seconds}s"
    )

    # API Key status - show masked, never show full key.
    api_key = config["api_key"]
    if api_key:
        masked_key = api_key[:4] + "..." + api_key[-4:] if len(api_key) > 8 else "****"
        st.success(f"API Key 已配置（{masked_key}）")
    else:
        st.warning("API Key 未配置。请设置 AFPY_LLM_API_KEY 环境变量。")

    # Provider configuration instructions.
    with st.expander("如何配置"):
        st.markdown("""
        **必需环境变量：**

        | 变量 | 说明 | 示例 |
        |----------|-------------|---------|
        | `AFPY_LLM_PROVIDER` | 提供方名称 | `kimi` 或 `openai` |
        | `AFPY_LLM_BASE_URL` | API 基础地址 | `https://api.moonshot.cn/v1` |
        | `AFPY_LLM_API_KEY` | 你的 API Key | `sk-...` |
        | `AFPY_LLM_MODEL` | 模型名称 | `kimi-k2` 或 `gpt-4o` |

        **Kimi 示例：**
        ```
        export AFPY_LLM_PROVIDER=kimi
        export AFPY_LLM_BASE_URL=https://api.moonshot.cn/v1
        export AFPY_LLM_API_KEY=your-kimi-api-key
        export AFPY_LLM_MODEL=kimi-k2
        ```

        **OpenAI 兼容接口示例：**
        ```
        export AFPY_LLM_PROVIDER=openai
        export AFPY_LLM_BASE_URL=https://api.openai.com/v1
        export AFPY_LLM_API_KEY=sk-your-key
        export AFPY_LLM_MODEL=gpt-4o
        ```

        **注意：** API Key 只从环境变量读取，不会保存到磁盘或应用配置中。
        """)

    st.divider()

    # ------------------------------------------------------------------
    # Web Search backend
    # ------------------------------------------------------------------
    st.subheader("网页搜索")

    search_tool = WebSearchTool()
    resolved_backend = search_tool._resolve_backend() or "duckduckgo"
    configured_backend = os.environ.get("AFPY_WEB_SEARCH_BACKEND", "").strip() or "(auto)"
    st.text_input("已配置后端", value=configured_backend, disabled=True)
    st.text_input("实际使用后端", value=resolved_backend, disabled=True)
    st.caption(
        "自动模式会根据 AFPY_LLM_PROVIDER / AFPY_LLM_BASE_URL 推断搜索后端。"
        "默认使用 `duckduckgo`，不需要 API Key。"
        "可用 AFPY_WEB_SEARCH_BACKEND 覆盖：duckduckgo | brave | tofu_search | kimi_builtin | kimi_formula。"
    )

    # ------------------------------------------------------------------
    # Runtime base directory
    # ------------------------------------------------------------------
    st.subheader("运行时")

    st.text_input("运行时目录", value=current_base, disabled=True)
    st.info(f"当前使用：{current_base}")

    st.divider()

    # ------------------------------------------------------------------
    # Workflow interaction mode
    # ------------------------------------------------------------------
    st.subheader("工作流推进")
    mode = st.radio(
        "默认推进方式",
        options=["auto", "manual"],
        index=0 if app_settings.workflow_continuation_mode == "auto" else 1,
        format_func=lambda value: {
            "auto": "自动：审批或评审决策后继续推进到下一个人工处理点",
            "manual": "手动：审批或评审决策后停住，由我点击继续",
        }[value],
        key="settings_workflow_continuation_mode",
    )
    if mode != app_settings.workflow_continuation_mode:
        app_settings.workflow_continuation_mode = mode
        app_settings_store.save(app_settings)
        st.success("工作流推进方式已保存。")
    st.caption(
        "也可以用环境变量 AFPY_WORKFLOW_CONTINUATION_MODE=auto|manual 设置首次默认值；"
        "页面保存后以运行时 settings.json 为准。"
    )

    st.divider()

    # ------------------------------------------------------------------
    # Storage paths
    # ------------------------------------------------------------------
    st.subheader("存储路径")

    workflows_path = Path(current_base) / "workflows"
    articles_path = Path(current_base) / "articles"
    events_path = Path(current_base) / "events"

    col1, col2, col3 = st.columns(3)
    with col1:
        st.text(f"工作流：{workflows_path}")
    with col2:
        st.text(f"文章：{articles_path}")
    with col3:
        st.text(f"事件：{events_path}")

    st.divider()

    # ------------------------------------------------------------------
    # Prompt source status
    # ------------------------------------------------------------------
    st.subheader("智能体提示词")

    from app.storage.prompt_store import get_all_prompts, is_prompt_available, _SOURCE_DIR

    available_prompts = get_all_prompts()
    if available_prompts:
        st.success(f"已加载 {len(available_prompts)} 个智能体提示词，来源：")
        st.text(f"来源：{_SOURCE_DIR}")
        for agent_name in sorted(available_prompts):
            st.text(f"  - {agent_name}")
    else:
        st.warning("未加载智能体提示词。请确认 article-forge 提示词资源已复制到位。")

    st.divider()

    # ------------------------------------------------------------------
    # About
    # ------------------------------------------------------------------
    st.subheader("关于")
    st.text("文章工坊 v0.2.0")
    st.text("本地多智能体写作工作流，支持人工介入")

    st.divider()

    # Actions.
    st.subheader("操作")
    if st.button("刷新设置"):
        st.rerun()
