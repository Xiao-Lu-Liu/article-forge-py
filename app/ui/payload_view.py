"""Shared Streamlit renderers for runtime payloads and approvals."""

from __future__ import annotations

import re
from typing import Any, Callable

import streamlit as st

from app.runtime.models import ApprovalRequest, ApprovalStatus, Run
from app.service.runtime_service import RuntimeService
from app.workflows.article.intent_clarification import extract_intent_clarification_prompt


def _build_post_resolve_feedback(
    runtime_service: RuntimeService,
    approval: ApprovalRequest,
) -> tuple[str, str]:
    """Return user-facing status after resolving an approval."""
    approvals = runtime_service.list_approvals_for_run(approval.run_id)
    new_pending = [
        item for item in approvals
        if item.status == ApprovalStatus.PENDING and item.approval_id != approval.approval_id
    ]
    if new_pending:
        latest = sorted(new_pending, key=lambda a: a.created_at)[-1]
        return (
            "warning",
            "审批已处理，但运行立即请求了新的审批。"
            f"新的待审批项：{latest.approval_id}（{latest.title}）。",
        )
    return (
        "success",
        f"审批已处理：{approval.approval_id}。运行已继续，暂无新的待审批项。",
    )


def _payload_label(key: str) -> str:
    labels = {
        "content": "内容",
        "content_preview": "内容预览",
        "arguments": "参数",
        "path": "文件路径",
        "prompt": "问题",
        "reason": "原因",
        "error": "错误",
        "timeout_seconds": "超时时间",
        "timeout_connect_seconds": "连接超时",
        "timeout_read_seconds": "读取超时",
        "timeout_write_seconds": "写入超时",
        "timeout_pool_seconds": "连接池超时",
        "max_retries": "最大重试次数",
        "max_attempts": "最大尝试次数",
        "stream_enabled": "是否流式输出",
        "retry_backoff_seconds": "重试退避时间",
    }
    return labels.get(key, key.replace("_", " "))


def render_payload(payload: dict[str, Any], *, key_prefix: str) -> None:
    """Render structured runtime payload data without collapsing JSON to one line."""
    for key, value in payload.items():
        label = _payload_label(key)
        field_key = f"{key_prefix}_{key}"

        if key in {"content", "content_preview", "arguments"} and isinstance(value, str):
            st.text_area(label, value=value, height=220, disabled=True, key=field_key)
        elif isinstance(value, dict):
            st.markdown(f"**{label}**")
            render_payload(value, key_prefix=field_key)
            with st.expander(f"{label} 原始 JSON", expanded=False):
                st.json(value, expanded=True)
        elif isinstance(value, list):
            st.markdown(f"**{label}**")
            st.json(value, expanded=True)
        else:
            st.text_input(label, value=str(value), disabled=True, key=field_key)


def render_approval_panel(
    approval: ApprovalRequest,
    runtime_service: RuntimeService,
    *,
    key_prefix: str,
    on_approved: Callable[[ApprovalRequest], None] | None = None,
) -> None:
    """Render one approval with full payload and resolution actions."""
    st.subheader(approval.title)
    st.caption(
        "这是工具权限请求。只有当下面的路径和内容符合预期时才批准。"
    )
    meta_1, meta_2, meta_3 = st.columns(3)
    meta_1.text_input("审批 ID", value=approval.approval_id, disabled=True, key=f"{key_prefix}_id")
    meta_2.text_input("工具范围", value=approval.scope.value, disabled=True, key=f"{key_prefix}_scope")
    meta_3.text_input("状态", value=approval.status.value, disabled=True, key=f"{key_prefix}_status")
    st.markdown("**为什么需要审批**")
    st.markdown(approval.reason or "_(empty)_")

    if approval.payload:
        st.markdown("**工具想做什么**")
        render_payload(approval.payload, key_prefix=f"{key_prefix}_payload")

    if approval.status != ApprovalStatus.PENDING:
        if approval.resolved_at:
            st.text(f"Resolved: {approval.resolved_at.strftime('%Y-%m-%d %H:%M:%S')}")
        return

    feedback = st.text_area(
        "反馈",
        key=f"{key_prefix}_feedback",
        placeholder="选填。拒绝审批或希望智能体调整时填写。",
        max_chars=500,
    )
    ask_message = st.text_area(
        "与智能体交流（审批前）",
        key=f"{key_prefix}_ask_message",
        placeholder="先和智能体确认方案。不会改变审批状态。",
        max_chars=1200,
    )
    normalized_feedback = feedback.strip() or None
    normalized_ask_message = ask_message.strip() or None
    pending_key = f"{key_prefix}_resolving"
    is_resolving = bool(st.session_state.get(pending_key, False))
    if is_resolving:
        st.info("处理中：正在提交审批并恢复运行…")
    ask_reply_key = f"{key_prefix}_ask_reply"
    ask_updated_key = f"{key_prefix}_ask_updated"
    ask_error_key = f"{key_prefix}_ask_error"
    ask_pending_key = f"{key_prefix}_asking"
    is_asking = bool(st.session_state.get(ask_pending_key, False))
    if is_asking:
        st.info("处理中：正在和智能体交流…")

    if st.button(
        "Ask Agent（先聊）",
        key=f"{key_prefix}_ask_agent",
        disabled=is_resolving or is_asking or not normalized_ask_message,
        help="先和智能体交流，审批状态保持 pending。",
    ):
        st.session_state[ask_pending_key] = True
        try:
            result = runtime_service.ask_agent_before_approval(
                approval.approval_id,
                normalized_ask_message or "",
            )
            st.session_state[ask_reply_key] = str(result.get("reply", ""))
            st.session_state[ask_updated_key] = bool(result.get("updated_pending", False))
            st.session_state[ask_error_key] = None
        except Exception as exc:
            st.session_state[ask_error_key] = str(exc)
        finally:
            st.session_state[ask_pending_key] = False
        st.rerun()

    ask_error = st.session_state.get(ask_error_key)
    if ask_error:
        st.error(f"与智能体交流失败：{ask_error}")
    ask_reply = st.session_state.get(ask_reply_key)
    if ask_reply:
        if st.session_state.get(ask_updated_key):
            st.success("待审批写入内容已更新，请核对后再批准。")
        st.markdown("**智能体回复（审批仍未处理）**")
        st.markdown(ask_reply)

    col1, col2, col3 = st.columns(3)
    with col1:
        if st.button(
            "Approve Once",
            key=f"{key_prefix}_approve_once",
            help="只允许这一次工具操作，然后继续运行。",
            disabled=is_resolving,
        ):
            st.session_state[pending_key] = True
            resolved = runtime_service.resolve_approval(
                approval.approval_id,
                ApprovalStatus.APPROVED_ONCE,
                normalized_feedback,
            )
            level, message = _build_post_resolve_feedback(runtime_service, resolved)
            if on_approved and level == "success":
                on_approved(resolved)
            st.session_state[f"{key_prefix}_resolve_level"] = level
            st.session_state[f"{key_prefix}_resolve_message"] = message
            st.session_state[pending_key] = False
            st.rerun()
    with col2:
        if st.button(
            "Deny",
            key=f"{key_prefix}_deny",
            help="拒绝这次工具操作。运行会停止或等待修正。",
            disabled=is_resolving,
        ):
            st.session_state[pending_key] = True
            runtime_service.resolve_approval(
                approval.approval_id,
                ApprovalStatus.DENIED,
                normalized_feedback,
            )
            st.session_state[f"{key_prefix}_resolve_level"] = "warning"
            st.session_state[f"{key_prefix}_resolve_message"] = (
                f"已拒绝审批：{approval.approval_id}。"
            )
            st.session_state[pending_key] = False
            st.rerun()
    with col3:
        if st.button(
            "Approve Always",
            key=f"{key_prefix}_approve_always",
            help="允许本次运行中匹配的后续工具操作。",
            disabled=is_resolving,
        ):
            st.session_state[pending_key] = True
            resolved = runtime_service.resolve_approval(
                approval.approval_id,
                ApprovalStatus.APPROVED_ALWAYS,
                normalized_feedback,
            )
            level, message = _build_post_resolve_feedback(runtime_service, resolved)
            if on_approved and level == "success":
                on_approved(resolved)
            st.session_state[f"{key_prefix}_resolve_level"] = level
            st.session_state[f"{key_prefix}_resolve_message"] = (
                f"{message}（总是批准）"
            )
            st.session_state[pending_key] = False
            st.rerun()

    level = st.session_state.pop(f"{key_prefix}_resolve_level", None)
    message = st.session_state.pop(f"{key_prefix}_resolve_message", None)
    if level == "warning" and message:
        st.warning(message)
    elif level == "success" and message:
        st.success(message)


def render_approval_review_card(
    approval: ApprovalRequest,
    runtime_service: RuntimeService,
    *,
    key_prefix: str,
    on_approved: Callable[[ApprovalRequest], None] | None = None,
) -> None:
    """Render a compact approval card that opens full details in a modal."""
    path = approval.payload.get("path")
    preview = approval.payload.get("content_preview") or approval.payload.get("content") or ""
    content = str(approval.payload.get("content") or preview or "")
    clarification_prompt = None
    if approval.scope.value == "fs_write" and "intent" in str(path or approval.title).lower():
        clarification_prompt = extract_intent_clarification_prompt(content)

    with st.container(border=True):
        col1, col2 = st.columns([4, 1])
        with col1:
            st.markdown(f"**需要权限：{approval.title}**")
            st.caption(f"工具操作：{approval.scope.value} · 状态：{approval.status.value}")
            if clarification_prompt:
                st.warning(
                    "这份定位输出里包含澄清问题。请先在工作流详情中回答，再把它当作普通文件写入处理。"
                )
                st.text_area(
                    "智能体问题预览",
                    value=clarification_prompt,
                    height=180,
                    disabled=True,
                    key=f"{key_prefix}_clarification_preview",
                )
            if path:
                st.text_input("文件路径", value=str(path), disabled=True, key=f"{key_prefix}_path")
            if preview:
                st.markdown("**内容预览（Markdown）**")
                st.markdown(str(preview))
                with st.expander("查看原始文本", expanded=False):
                    st.text_area(
                        "内容预览原文",
                        value=str(preview),
                        height=120,
                        disabled=True,
                        key=f"{key_prefix}_preview_raw",
                    )

        @st.dialog(f"Review: {approval.title}")
        def review_dialog() -> None:
            render_approval_panel(
                approval,
                runtime_service,
                key_prefix=f"{key_prefix}_dialog",
                on_approved=on_approved,
            )

        dialog_state_key = f"{key_prefix}_show_dialog"
        with col2:
            if approval.status == ApprovalStatus.PENDING:
                if st.button("查看并处理", key=f"{key_prefix}_review", help="打开完整审批详情和处理按钮。"):
                    st.session_state[dialog_state_key] = True
                    st.rerun()
                if st.session_state.get(dialog_state_key, False):
                    review_dialog()
            else:
                if st.session_state.get(dialog_state_key, False):
                    st.session_state[dialog_state_key] = False
                st.text(approval.status.value)


def render_human_input_card(
    run: Run,
    runtime_service: RuntimeService,
    *,
    key_prefix: str,
) -> None:
    """Render a human-input prompt for a run waiting on the user's answer."""
    prompt = "当前运行在等待你的输入。"
    if run.current_step:
        prompt = str(run.current_step.get("arguments", {}).get("prompt", prompt))

    with st.container(border=True):
        st.markdown("**等待人工输入**")
        st.caption("这不是工具审批。请先看等待原因，再提交处理意见。")

        error_text = (run.last_error or "").strip()
        if error_text.startswith("Artifact policy violation:"):
            st.error("等待类型：写入路径违规（Artifact Policy Violation）")
            allowed_match = re.search(r"may write only (\[.*?\])", error_text)
            actual_match = re.search(r"received path '([^']+)'", error_text)
            allowed_paths_text = ""
            if allowed_match:
                allowed_paths_text = allowed_match.group(1)
                st.text_area(
                    "允许写入路径",
                    value=allowed_paths_text,
                    height=100,
                    disabled=True,
                    key=f"{key_prefix}_allowed_paths",
                )
            if actual_match:
                st.text_input(
                    "本次违规路径",
                    value=actual_match.group(1),
                    disabled=True,
                    key=f"{key_prefix}_invalid_path",
                )
            if allowed_paths_text:
                st.info(
                    "建议回复：请重跑 plan.md，并只写以下允许路径："
                    f"{allowed_paths_text}"
                )
            else:
                st.info("建议回复：请重跑 plan.md，并只写本轮允许生成的文件路径。")
            st.caption("如果你同意这条建议，可直接把它作为处理意见提交。")
        elif error_text:
            st.warning("等待类型：运行中断后等待人工恢复")
            st.text_area(
                "错误详情",
                value=error_text,
                height=100,
                disabled=True,
                key=f"{key_prefix}_error_detail",
            )
        else:
            st.info("等待类型：智能体提问（需要你提供业务输入）")

        st.text_area("问题", value=prompt, height=120, disabled=True, key=f"{key_prefix}_prompt")
        answer = st.text_area(
            "你的处理意见",
            key=f"{key_prefix}_answer",
            height=140,
            placeholder="输入你的回答或恢复指令。内容会发回同一个运行继续执行。",
        )
        if st.button("提交回答", key=f"{key_prefix}_send", disabled=not answer.strip()):
            runtime_service.submit_human_response(run.run_id, answer)
            st.rerun()
