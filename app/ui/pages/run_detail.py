"""Run Detail page for Streamlit UI.

Shows detailed information about a specific run and its events.
"""

from __future__ import annotations

import time
import streamlit as st

from app.service.runtime_service import RuntimeService
from app.service.workflow_service import WorkflowService
from app.runtime.models import Run
from app.ui.main import get_runtime_service, get_workflow_service
from app.ui.payload_view import render_approval_review_card, render_human_input_card, render_payload


def _filter_runs_linked_to_existing_workflows(
    runtime_service: RuntimeService,
    workflow_service: WorkflowService,
    runs: list[Run],
) -> list[Run]:
    """Keep only runs whose session points to an existing workflow."""
    existing_workflow_ids = {
        workflow.workflow_run_id for workflow in workflow_service.list_workflows()
    }
    filtered: list[Run] = []
    for run in runs:
        session = runtime_service.get_session(run.session_id)
        if session is None or not session.workflow_run_id:
            continue
        if session.workflow_run_id in existing_workflow_ids:
            filtered.append(run)
    return filtered


def render():
    """Render the run detail page."""
    st.header("运行详情")

    runtime_service = get_runtime_service()
    workflow_service = get_workflow_service()
    if st.button("刷新运行列表", key="run_detail_refresh_runs"):
        st.rerun()

    # Run selector.
    runs = _filter_runs_linked_to_existing_workflows(
        runtime_service,
        workflow_service,
        runtime_service.list_runs(),
    )

    if not runs:
        st.info("没有关联到现存文章工作流的运行记录。")
        return

    runs = sorted(runs, key=lambda r: r.updated_at, reverse=True)

    # Create a mapping from run_id to run for display.
    run_options = {r.run_id: r for r in runs}
    selected_run_id = st.selectbox(
        "选择运行",
        options=list(run_options.keys()),
        format_func=lambda run_id: (
            f"{run_options[run_id].updated_at.strftime('%Y-%m-%d %H:%M:%S')} | "
            f"{run_options[run_id].agent_name} | "
            f"{run_options[run_id].status.value} | "
            f"{run_id[:8]}"
        ),
    )

    if not selected_run_id:
        return

    run = run_options[selected_run_id]
    live_key = f"run_live_mode_{selected_run_id}"
    interval_key = f"run_live_interval_{selected_run_id}"
    if live_key not in st.session_state:
        st.session_state[live_key] = True
    if interval_key not in st.session_state:
        st.session_state[interval_key] = 3
    col_live_1, col_live_2, col_live_3 = st.columns([1, 1, 2])
    with col_live_1:
        live_mode = st.toggle("实时刷新", key=live_key)
    with col_live_2:
        refresh_interval = st.selectbox(
            "刷新间隔（秒）",
            options=[2, 3, 5, 10],
            key=interval_key,
        )
    with col_live_3:
        if live_mode:
            st.caption("实时刷新已开启：当前运行会自动更新。")

    events = runtime_service.get_events(selected_run_id)
    cursor_key = f"run_detail_event_cursor_{selected_run_id}"
    last_seen = int(st.session_state.get(cursor_key, 0))
    new_events = max(0, len(events) - last_seen)
    st.session_state[cursor_key] = len(events)
    latest_event = events[-1] if events else None

    # Display run details.
    col1, col2 = st.columns(2)

    with col1:
        st.subheader("基础信息")
        st.text_input("运行 ID", value=run.run_id, disabled=True)
        st.text_input("会话 ID", value=run.session_id, disabled=True)
        st.text_input("智能体", value=run.agent_name, disabled=True)
        st.text_input("状态", value=run.status.value, disabled=True)

    with col2:
        st.subheader("执行信息")
        st.text_input("输入引用", value=run.input_ref or "无", disabled=True)
        st.text_input("输出引用", value=run.output_ref or "无", disabled=True)
        st.text_input("最后错误", value=run.last_error or "无", disabled=True)

    st.divider()

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("事件数", len(events))
        if new_events > 0:
            st.caption(f"新增：{new_events}")
    with col2:
        st.metric("最新事件", latest_event.event_type if latest_event else "无")
    with col3:
        st.metric("运行状态", run.status.value)

    if run.status.value == "running" and latest_event:
        if latest_event.event_type == "llm.request.started":
            payload = latest_event.payload
            st.info(
                "大模型请求进行中 | "
                f"timeout={payload.get('timeout_seconds')}s(connect={payload.get('timeout_connect_seconds')}s, "
                f"read={payload.get('timeout_read_seconds')}s, write={payload.get('timeout_write_seconds')}s, "
                f"pool={payload.get('timeout_pool_seconds')}s) retries={payload.get('max_retries')} "
                f"attempts={payload.get('max_attempts')} stream={payload.get('stream_enabled')} "
                f"backoff={payload.get('retry_backoff_seconds')}s"
            )
        elif latest_event.event_type == "llm.response.received":
            st.info("已收到大模型响应。如果运行状态还没有更新，请刷新。")

    if run.output_ref:
        st.divider()
        st.subheader("助手输出")
        st.markdown(run.output_ref)

    if run.status.value == "waiting_human":
        st.divider()
        render_human_input_card(
            run,
            runtime_service,
            key_prefix=f"run_human_input_{run.run_id}",
        )

    st.divider()

    # Timestamps.
    col1, col2 = st.columns(2)
    with col1:
        st.text_input("创建时间", value=run.created_at.strftime("%Y-%m-%d %H:%M:%S"), disabled=True)
    with col2:
        st.text_input("更新时间", value=run.updated_at.strftime("%Y-%m-%d %H:%M:%S"), disabled=True)

    # Current step.
    if run.current_step:
        st.divider()
        st.subheader("当前步骤")
        render_payload(run.current_step, key_prefix=f"run_current_step_{run.run_id}")

    approvals = runtime_service.list_approvals_for_run(selected_run_id)
    if approvals:
        st.divider()
        st.subheader("审批")
        pending = [approval for approval in approvals if approval.status.value == "pending"]
        if pending:
            st.warning(f"这个运行有 {len(pending)} 个审批待处理。")
        for approval in reversed(approvals):
            render_approval_review_card(
                approval,
                runtime_service,
                key_prefix=f"run_approval_{approval.approval_id}",
            )

    # Events timeline.
    st.divider()
    st.subheader("事件时间线")

    if not events:
        st.info("这个运行还没有事件记录。")
    else:
        # Show events in reverse chronological order (newest first).
        for event in reversed(events):
            with st.expander(f"{event.timestamp.strftime('%Y-%m-%d %H:%M:%S')} - {event.event_type}"):
                if event.session_id:
                    st.text(f"Session：{event.session_id}")
                if event.payload:
                    st.markdown("**载荷**")
                    render_payload(
                        event.payload,
                        key_prefix=f"event_{event.run_id}_{event.timestamp.timestamp()}",
                    )

    if live_mode and run.status.value in ("running", "waiting_approval", "waiting_human"):
        st.caption(f"{refresh_interval} 秒后自动刷新...")
        time.sleep(refresh_interval)
        st.rerun()
