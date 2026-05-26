"""Main Streamlit application entry point.

This is the entry point for the Streamlit UI. It sets up the navigation
and provides the shared service initialization.
"""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from app.runtime.bootstrap import RuntimeBootstrap
from app.runtime.paths import workspace_dir
from app.service.runtime_service import RuntimeService
from app.service.workflow_step_executor import WorkflowStepExecutor
from app.storage.workflow_store import WorkflowStore

load_dotenv(Path(__file__).parent.parent.parent / ".env")

# Default runtime base directory.
DEFAULT_RUNTIME_BASE = Path(os.environ.get("AFPY_RUNTIME_BASE", "runtime"))
WORKFLOW_SERVICE_CACHE_VERSION = "slug-policy-v2"


@st.cache_resource
def get_workflow_service(cache_version: str = WORKFLOW_SERVICE_CACHE_VERSION):
    """Get or create the WorkflowService singleton."""
    from app.service.workflow_service import WorkflowService
    from app.storage.article_store import ArticleStore
    from app.workflows.article.checkpoint import CheckpointService

    _ = cache_version
    base = DEFAULT_RUNTIME_BASE
    store = WorkflowStore(base)
    article_store = ArticleStore(workspace_dir(base))
    checkpoint_service = CheckpointService(base)
    return WorkflowService(store, article_store, checkpoint_service)


@st.cache_resource
def get_runtime_service() -> RuntimeService:
    """Get or create the RuntimeService singleton."""
    bootstrap = get_runtime_bootstrap()
    return RuntimeService(
        bootstrap.state_store,
        bootstrap.event_store,
        bootstrap.approval_store,
        bootstrap.approval_service,
        bootstrap.run_engine,
        bootstrap.session_manager,
    )


@st.cache_resource
def get_runtime_bootstrap() -> RuntimeBootstrap:
    """Get or create the RuntimeBootstrap singleton."""
    return RuntimeBootstrap(DEFAULT_RUNTIME_BASE)


@st.cache_resource
def get_workflow_step_executor() -> WorkflowStepExecutor:
    """Get or create the background workflow step executor."""
    return WorkflowStepExecutor(DEFAULT_RUNTIME_BASE)


# Configure the page.
st.set_page_config(
    page_title="文章工坊",
    page_icon="📝",
    layout="wide",
)

# Navigation pages.
PAGES = {
    "工作台": "dashboard",
    "工作流详情": "workflow_detail",
    "高级：运行详情": "run_detail",
    "设置": "settings",
}


def _apply_global_style() -> None:
    """Apply a restrained operations-console style across Streamlit pages."""
    st.markdown(
        """
        <style>
        :root {
            --af-surface: #fbfaf7;
            --af-panel: #ffffff;
            --af-ink: #111814;
            --af-muted: #46524a;
            --af-line: #cfc8b8;
            --af-accent: #236653;
            --af-warn: #8a4d0f;
            --af-danger: #8f2f2f;
        }
        .stApp {
            background: var(--af-surface);
            color: var(--af-ink);
        }
        .stApp p,
        .stApp span,
        .stApp label,
        .stApp div,
        .stApp h1,
        .stApp h2,
        .stApp h3,
        .stApp h4,
        .stApp li {
            color: var(--af-ink);
        }
        [data-testid="stSidebar"] {
            background: #111814;
        }
        [data-testid="stSidebar"] p,
        [data-testid="stSidebar"] span,
        [data-testid="stSidebar"] label,
        [data-testid="stSidebar"] h1,
        [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3,
        [data-testid="stSidebar"] div {
            color: #f6f4ef;
        }
        [data-testid="stSidebar"] [role="radiogroup"] label {
            border-radius: 7px;
            padding: 0.15rem 0.25rem;
        }
        [data-testid="stSidebar"] [role="radiogroup"] label:hover {
            background: rgba(255,255,255,0.12);
        }
        input,
        textarea,
        [data-baseweb="select"] div,
        [data-baseweb="input"] input,
        [data-baseweb="textarea"] textarea,
        input[disabled],
        textarea[disabled],
        [data-baseweb="input"] input[disabled],
        [data-baseweb="textarea"] textarea[disabled] {
            color: #111814 !important;
            background: #ffffff !important;
        }
        /* Force dark text inside disabled Streamlit text_area / text_input wrappers */
        div[data-testid="stTextArea"] textarea,
        div[data-testid="stTextInput"] input {
            color: #111814 !important;
        }
        div[data-testid="stTextArea"] textarea[disabled],
        div[data-testid="stTextInput"] input[disabled] {
            color: #111814 !important;
            background: #ffffff !important;
            -webkit-text-fill-color: #111814 !important;
            opacity: 1 !important;
        }
        button[kind="primary"],
        div[data-testid="stButton"] button {
            color: #111814 !important;
            background: #ffffff !important;
            border: 1px solid #b9b09f !important;
        }
        button[data-testid="stBaseButton-segmented_control"] {
            color: #111814 !important;
            background: #ffffff !important;
            border: 1px solid #b9b09f !important;
        }
        button[data-testid="stBaseButton-segmented_control"] *,
        button[data-testid="stBaseButton-segmented_controlActive"] * {
            color: inherit !important;
        }
        button[data-testid="stBaseButton-segmented_controlActive"] {
            color: #ffffff !important;
            background: #236653 !important;
            border: 1px solid #236653 !important;
        }
        details {
            color: #111814 !important;
            background: #ffffff !important;
            border-color: #cfc8b8 !important;
        }
        details summary {
            color: #111814 !important;
            background: #ffffff !important;
            border-color: #cfc8b8 !important;
        }
        details summary * {
            color: #111814 !important;
        }
        h1, h2, h3 {
            letter-spacing: 0;
        }
        div[data-testid="stMetric"] {
            background: rgba(255,255,255,0.76);
            border: 1px solid var(--af-line);
            border-radius: 8px;
            padding: 0.75rem 0.85rem;
        }
        div[data-testid="stExpander"] {
            border-color: var(--af-line);
            border-radius: 8px;
            background: rgba(255,255,255,0.62);
        }
        .af-callout {
            border: 1px solid var(--af-line);
            border-left: 5px solid var(--af-accent);
            background: #ffffff;
            color: var(--af-ink);
            border-radius: 8px;
            padding: 0.85rem 1rem;
            margin: 0.65rem 0 1rem 0;
        }
        .af-callout strong {
            display: block;
            margin-bottom: 0.2rem;
        }
        .af-muted {
            color: var(--af-muted);
            font-size: 0.92rem;
        }
        .af-step {
            border: 1px solid var(--af-line);
            background: #ffffff;
            color: var(--af-ink);
            border-radius: 8px;
            padding: 0.75rem 0.85rem;
            min-height: 6.25rem;
        }
        .af-step small {
            color: var(--af-muted);
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }
        .af-step strong {
            display: block;
            margin-top: 0.25rem;
            font-size: 1rem;
        }
        /* Dialog styling: ensure dark text on light background */
        [data-testid="stDialog"] div {
            color: var(--af-ink) !important;
        }
        [data-testid="stDialog"] > div > div {
            background: var(--af-panel) !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def main():
    """Main application entry point."""
    _apply_global_style()
    st.title("文章工坊")

    # Sidebar navigation.
    st.sidebar.title("导航")
    st.sidebar.caption(
        "主要操作都在工作流详情完成。高级页面仅用于诊断。"
    )
    selection = st.sidebar.radio("前往", list(PAGES.keys()))

    # Import and run the selected page.
    page_module = __import__(f"app.ui.pages.{PAGES[selection]}", fromlist=["render"])

    if hasattr(page_module, "render"):
        page_module.render()
    else:
        st.error(f"页面 {selection} 缺少 render() 函数。")


if __name__ == "__main__":
    main()
