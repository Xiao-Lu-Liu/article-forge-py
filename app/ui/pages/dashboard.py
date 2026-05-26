"""Dashboard page for Streamlit UI.

Shows overview of all workflows and pending approvals.
"""

from __future__ import annotations

import streamlit as st

from app.service.runtime_service import RuntimeService
from app.service.workflow_service import WorkflowService
from app.workflows.article.input import ArticleWorkflowInput


def render():
    """Render the dashboard page."""
    st.header("工作台")

    # Get services.
    workflow_service = get_workflow_service()
    runtime_service = get_runtime_service()

    # Workflow creation form.
    st.subheader("新建文章")
    with st.form("create_workflow", clear_on_submit=True):
        new_slug = st.text_input(
            "文章标识",
            placeholder="我的文章-01",
            max_chars=64,
            help=(
                "3-64 个字符。支持中文、小写字母、数字和单个连字符。不能包含空格或路径字符。"
            ),
        )
        raw_idea = st.text_area(
            "文章想法",
            placeholder="你想写什么？",
            help="必填。这篇文章的核心主题或角度。",
            max_chars=2000,
        )
        col1, col2 = st.columns(2)
        with col1:
            target_reader = st.text_input(
                "目标读者",
                placeholder="例如：中级开发者",
                max_chars=200,
                help="选填。这篇文章写给谁？",
            )
        with col2:
            article_type = st.selectbox(
                "文章类型",
                options=["", "入门", "设计", "架构", "实战", "进阶", "评论"],
                help="选填。文章类型。",
            )
        st.caption("系列文章可填写下面三项。系统会在写作前生成 series-context.md，用来承接上一篇。")
        col_series_1, col_series_2 = st.columns(2)
        with col_series_1:
            series_name = st.text_input(
                "系列名称",
                placeholder="例如：Agent Memory 深度系列",
                max_chars=200,
                help="选填。用于约束本篇在系列中的位置。",
            )
        with col_series_2:
            series_position = st.text_input(
                "系列位置",
                placeholder="例如：第 2 篇 / Article 2",
                max_chars=100,
                help="选填。说明这是系列中的第几篇或承担什么位置。",
            )
        previous_article_slug = st.text_input(
            "上一篇文章标识或路径",
            placeholder="例如：agent的记忆 或 articles/agent的记忆/final.md",
            max_chars=300,
            help="选填。优先填写已有工作流 slug；也可以填写 workspace 内 markdown 路径。",
        )
        source_materials = st.text_area(
            "参考材料",
            placeholder="参考链接、文档、旧稿或其他材料...",
            max_chars=2000,
            help="选填。写作时可使用的来源或参考材料。",
        )
        constraints = st.text_area(
            "写作约束",
            placeholder="风格要求、篇幅限制、需要避免的内容...",
            max_chars=1000,
            help="选填。这篇文章的限制和要求。",
        )
        submitted = st.form_submit_button("创建文章", use_container_width=True)

        if submitted:
            normalized_slug = new_slug.strip()
            if not normalized_slug:
                st.error("错误：文章标识不能为空。")
                st.stop()
            if not raw_idea or not raw_idea.strip():
                st.error("错误：文章想法不能为空。")
                st.stop()
            try:
                input_data = ArticleWorkflowInput(
                    slug=normalized_slug,
                    raw_idea=raw_idea.strip(),
                    target_reader=target_reader.strip() or None,
                    article_type=article_type or None,
                    series_name=series_name.strip() or None,
                    series_position=series_position.strip() or None,
                    previous_article_slug=previous_article_slug.strip() or None,
                    source_materials=source_materials.strip() or None,
                    constraints=constraints.strip() or None,
                )
                workflow = workflow_service.create_workflow(input_data)
                st.success(f"已创建文章：{workflow.slug}")
                st.rerun()
            except ValueError as e:
                st.error(f"错误：{e}")

    st.divider()

    # Workflows section.
    st.subheader("文章工作流")
    workflows = workflow_service.list_workflows()

    if not workflows:
        st.info("还没有文章。请先用上方表单创建一篇。")
    else:
        # Summary stats.
        col1, col2, col3 = st.columns(3)
        running = sum(1 for w in workflows if w.status.value == "running")
        waiting = sum(1 for w in workflows if w.status.value in ("waiting_checkpoint", "waiting_approval"))
        completed = sum(1 for w in workflows if w.status.value == "completed")

        col1.metric("文章总数", len(workflows))
        col2.metric("进行中", running + waiting)
        col3.metric("已完成", completed)

        st.divider()

        # Pending approvals.
        pending = runtime_service.list_pending_approvals()
        if pending:
            st.warning(f"有 {len(pending)} 个审批需要处理")

        # Workflow table with actions.
        st.subheader("全部文章")
        header = st.columns([2.2, 1.4, 1.2, 0.8, 1.6, 1.2])
        header[0].markdown("**文章标识**")
        header[1].markdown("**阶段**")
        header[2].markdown("**状态**")
        header[3].markdown("**轮次**")
        header[4].markdown("**更新时间**")
        header[5].markdown("**操作**")

        for w in workflows:
            row = st.columns([2.2, 1.4, 1.2, 0.8, 1.6, 1.2])
            row[0].text(w.slug)
            row[1].text(w.stage.value)
            row[2].text(w.status.value)
            row[3].text(str(w.round))
            row[4].text(w.updated_at.strftime("%Y-%m-%d %H:%M"))
            if row[5].button("删除", key=f"dashboard_delete_{w.workflow_run_id}"):
                if workflow_service.delete_workflow(w.slug):
                    st.success(f"已删除文章：{w.slug}")
                else:
                    st.warning(f"删除失败或文章不存在：{w.slug}")
                st.rerun()

    st.divider()

    # Quick actions.
    st.subheader("快捷操作")
    if st.button("刷新", use_container_width=True):
        st.rerun()


# ------------------------------------------------------------------
# Service getters (wired from app/ui/main.py)
# ------------------------------------------------------------------

def get_workflow_service() -> WorkflowService:
    from app.ui.main import get_workflow_service as _get
    return _get()


def get_runtime_service() -> RuntimeService:
    from app.ui.main import get_runtime_service as _get
    return _get()
