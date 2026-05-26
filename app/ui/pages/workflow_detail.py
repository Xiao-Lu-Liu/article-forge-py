"""Workflow Detail page for Streamlit UI.

Shows detailed information about a specific workflow with step, artifact display, and checkpoint actions.
"""

from __future__ import annotations

from datetime import datetime, timezone
import time
import streamlit as st

from app.runtime.models import ApprovalStatus
from app.service.workflow_step_executor import recover_stale_workflow_step
from app.service.runtime_service import RuntimeService
from app.service.workflow_service import WorkflowService
from app.storage.app_settings import AppSettingsStore
from app.ui.main import (
    DEFAULT_RUNTIME_BASE,
    get_runtime_bootstrap,
    get_runtime_service,
    get_workflow_service,
    get_workflow_step_executor,
)
from app.ui.payload_view import render_approval_review_card, render_human_input_card, render_payload
from app.workflows.article.intent_clarification import (
    extract_intent_clarification_prompt,
    extract_intent_options,
    extract_intent_protocol_metadata,
    extract_recommended_option_id,
)
from app.workflows.article.checkpoint_policy import allowed_resolutions, checkpoint_label


def _continue_workflow_until_input(
    *,
    selected_slug: str,
    workflow_service: WorkflowService,
    runtime_service: RuntimeService,
    step_executor,
) -> bool:
    """Start background continuation when the workflow is immediately runnable."""
    workflow = workflow_service.get_workflow(selected_slug)
    if workflow is None or workflow.status.value != "running":
        return False
    if workflow.latest_run_id:
        latest_run = runtime_service.get_run(workflow.latest_run_id)
        if latest_run and latest_run.status.value in (
            "running",
            "waiting_approval",
            "waiting_human",
        ):
            return False
    if step_executor.is_running(selected_slug):
        return False
    input_data = workflow_service.get_workflow_input(selected_slug)
    step_executor.start_step(
        selected_slug,
        "",
        input_data,
        run_until_input=True,
    )
    return True


def _auto_continue_after_interaction_enabled() -> bool:
    settings = AppSettingsStore(DEFAULT_RUNTIME_BASE).load()
    return settings.workflow_continuation_mode == "auto"


DESIGN_VERSIONS = {
    "引导模式": "一步一步处理当前工作流：先看下一步，再回答问题/审批，最后看产物。",
    "紧凑模式": "压缩说明文字，保留核心按钮和状态，适合已经熟悉流程的人。",
    "诊断模式": "展开运行、审批、事件和工具调用细节，定位问题时使用。",
}

STATUS_HELP = {
    "created": "还没开始，先运行工作流。",
    "running": "工作流正在推进。",
    "stepping": "后台步骤正在执行。",
    "waiting_approval": "系统要写文件或执行受限操作，需要你审批。",
    "waiting_human": "正在等待人工输入：可能是智能体提问，也可能是运行异常后的恢复处理。",
    "waiting_checkpoint": "文章阶段需要你选择继续、重写或拒绝。",
    "completed": "工作流已完成。",
    "blocked": "工作流被阻塞，需要先处理原因。",
    "failed": "上一步失败，可以查看原因后重试。",
}

STAGE_HELP = {
    "idea_received": "已收到文章想法，通常下一步是确认定位。",
    "plan_ready": "计划阶段正在推进，具体下一步以服务层动作判断为准。",
    "draft_ready": "初稿已生成，准备评审。",
    "review_ready": "评审结果已生成，可能需要重写或继续。",
    "fact_check_ready": "事实核验已完成，准备最终修订。",
    "final_ready": "定稿已生成，准备发布或更新导航。",
    "published": "文章已发布。",
}


def _friendly_status(status: str) -> str:
    return STATUS_HELP.get(status, "查看下方当前任务和运行诊断。")


NEXT_AGENT_LABELS = {
    "intent_clarifier": "定位澄清",
    "researcher": "资料研究",
    "planner": "生成计划",
    "contract_validator": "计划验证",
    "writer": "生成稿件",
    "reviewer": "评审",
    "fact_checker": "事实核验",
    "finalizer": "最终修订",
}

NEXT_ACTION_LABELS = {
    "run_agent": "运行下一步智能体",
    "resolve_checkpoint": "处理阶段决策",
    "answer_agent_question": "回答智能体问题",
    "step_in_progress": "等待后台步骤完成",
    "blocked": "处理阻塞原因",
    "complete": "查看最终产物",
}


def _friendly_stage(stage: str, next_action=None) -> str:
    if next_action and next_action.agent:
        label = NEXT_AGENT_LABELS.get(next_action.agent, next_action.agent)
        return f"服务层判断下一步是：{label}。"
    return STAGE_HELP.get(stage, "查看当前产物和下一步说明。")


def _friendly_next_action(next_action) -> tuple[str, str]:
    if not next_action:
        return "查看状态", "服务层暂未给出下一步动作，请刷新或查看诊断信息。"
    title = NEXT_ACTION_LABELS.get(next_action.action_type, "继续工作流")
    if next_action.agent:
        agent_label = NEXT_AGENT_LABELS.get(next_action.agent, next_action.agent)
        return title, f"服务层当前判断应执行：{agent_label}。点击继续后会按这个动作推进。"
    return title, next_action.description


def _format_workflow_option(workflow) -> str:
    """Show enough context in the selector to avoid picking a stale workflow."""
    updated = workflow.updated_at.strftime("%m-%d %H:%M")
    return f"{workflow.slug} · {workflow.status.value} · {workflow.stage.value} · {updated}"


def render():
    """Render the workflow detail page."""
    st.header("工作流详情")
    st.caption("主操作台：运行工作流、回答智能体问题、处理文件审批、查看产物都在这里完成。")

    workflow_service = get_workflow_service()
    runtime_service = get_runtime_service()
    step_executor = get_workflow_step_executor()
    bootstrap = get_runtime_bootstrap()

    # Workflow selector.
    workflows = sorted(
        workflow_service.list_workflows(),
        key=lambda item: item.updated_at,
        reverse=True,
    )

    if not workflows:
        st.info("还没有工作流。")
        return

    mode_key = "workflow_detail_design_version"
    design_version = st.segmented_control(
        "界面模式",
        options=list(DESIGN_VERSIONS.keys()),
        default="引导模式",
        key=mode_key,
    )
    st.caption(DESIGN_VERSIONS[design_version])
    guided_mode = design_version == "引导模式"
    compact_mode = design_version == "紧凑模式"
    debug_mode = design_version == "诊断模式"

    # Select by workflow_run_id to avoid UI mismatch between displayed slug and loaded run.
    id_to_slug = {w.workflow_run_id: w.slug for w in workflows}
    id_to_workflow = {w.workflow_run_id: w for w in workflows}
    workflow_ids = list(id_to_slug.keys())
    selected_id_key = "workflow_detail_selected_id"
    if st.session_state.get(selected_id_key) not in workflow_ids:
        st.session_state[selected_id_key] = workflow_ids[0]

    selector_col, live_col = st.columns([3, 2])
    with selector_col:
        selected_workflow_id = st.selectbox(
            "选择工作流",
            options=workflow_ids,
            format_func=lambda run_id: _format_workflow_option(id_to_workflow[run_id]),
            key=selected_id_key,
            help="选择要继续处理的文章任务。",
        )

    selected_slug = id_to_slug.get(selected_workflow_id)
    if not selected_slug:
        return

    live_key = f"workflow_live_mode_{selected_slug}"
    interval_key = f"workflow_live_interval_{selected_slug}"
    if live_key not in st.session_state:
        st.session_state[live_key] = False
    if interval_key not in st.session_state:
        st.session_state[interval_key] = 3

    auto_continue_after_interaction = _auto_continue_after_interaction_enabled()

    # Refresh workflow data after actions.
    workflow = workflow_service.get_workflow(selected_slug)
    if workflow is None:
        st.error("找不到工作流。")
        return
    if workflow.workflow_run_id != selected_workflow_id:
        st.warning(
            "刷新时工作流选择发生变化，正在重新加载最新选中的工作流。"
        )
        st.rerun()

    # Precompute pending approvals before rendering Live toggle so we can safely
    # set session state without mutating a widget key after instantiation.
    pending_for_latest_run = []
    if workflow.latest_run_id:
        latest_run_for_live = runtime_service.get_run(workflow.latest_run_id)
        if latest_run_for_live:
            approvals_for_live = runtime_service.list_approvals_for_run(latest_run_for_live.run_id)
            pending_for_latest_run = [
                approval for approval in approvals_for_live if approval.status.value == "pending"
            ]
    if pending_for_latest_run:
        st.session_state[live_key] = False

    if guided_mode:
        with st.expander("如何使用这个页面", expanded=True):
            st.markdown(
                """
                1. 看 **现在该做什么**，它会告诉你当前最该做的动作。
                2. 如果看到 **智能体问题**，先回答问题；这不是审批。
                3. 如果看到 **需要权限**，再检查路径和内容后审批；这是工具权限。
                4. 产物在 **产物**，故障细节在 **诊断模式** 里看。
                """
            )

    with live_col:
        live_inner_1, live_inner_2 = st.columns([1, 1])
        with live_inner_1:
            live_mode = st.toggle("实时刷新", key=live_key)
        with live_inner_2:
            refresh_interval = st.selectbox(
                "秒数",
                options=[2, 3, 5, 10],
                key=interval_key,
            )
        if live_mode:
            st.caption("正在自动刷新当前运行和事件。")
        if auto_continue_after_interaction:
            st.caption("推进模式：自动")
        else:
            st.caption("推进模式：手动")

    # ------------------------------------------------------------------
    # Article Input Summary
    # ------------------------------------------------------------------
    input_data = workflow_service.get_workflow_input(selected_slug)

    with st.expander("文章简报", expanded=debug_mode):
        if input_data:
            st.text_input(
                "文章标识",
                value=input_data.slug,
                disabled=True,
                key=f"article_input_slug_{selected_slug}",
            )
            st.text_area(
                "原始想法",
                value=input_data.raw_idea,
                disabled=True,
                height=100,
                key=f"article_input_raw_idea_{selected_slug}",
            )
            if input_data.target_reader:
                st.text_input(
                    "目标读者",
                    value=input_data.target_reader,
                    disabled=True,
                    key=f"article_input_target_reader_{selected_slug}",
                )
            if input_data.article_type:
                st.text_input(
                    "文章类型",
                    value=input_data.article_type,
                    disabled=True,
                    key=f"article_input_article_type_{selected_slug}",
                )
            if input_data.series_name:
                st.text_input(
                    "系列名称",
                    value=input_data.series_name,
                    disabled=True,
                    key=f"article_input_series_name_{selected_slug}",
                )
            if input_data.series_position:
                st.text_input(
                    "系列位置",
                    value=input_data.series_position,
                    disabled=True,
                    key=f"article_input_series_position_{selected_slug}",
                )
            if input_data.previous_article_slug:
                st.text_input(
                    "上一篇文章",
                    value=input_data.previous_article_slug,
                    disabled=True,
                    key=f"article_input_previous_article_slug_{selected_slug}",
                )
            if input_data.source_materials:
                st.text_area(
                    "参考材料",
                    value=input_data.source_materials,
                    disabled=True,
                    height=80,
                    key=f"article_input_source_materials_{selected_slug}",
                )
            if input_data.constraints:
                st.text_area(
                    "写作约束",
                    value=input_data.constraints,
                    disabled=True,
                    height=80,
                    key=f"article_input_constraints_{selected_slug}",
                )
        else:
            st.warning(
                "找不到文章输入。这通常表示该工作流创建于旧版本，或输入文件缺失。"
            )
            st.caption(
                "你仍然可以查看产物和历史记录。若要正常运行，建议从工作台新建一篇完整文章。"
            )

    # ------------------------------------------------------------------
    # Next Action
    # ------------------------------------------------------------------
    next_action = workflow_service.get_next_action(selected_slug)
    if next_action:
        st.markdown(
            f"""
            <div class="af-callout">
              <strong>下一步</strong>
              {_friendly_next_action(next_action)[1]}
              <div class="af-muted">服务层动作：{next_action.action_type} · agent：{next_action.agent or "无"} · 当前阶段：{workflow.stage.value}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # ------------------------------------------------------------------
    # Do This Now
    # ------------------------------------------------------------------
    latest_run = runtime_service.get_run(workflow.latest_run_id) if workflow.latest_run_id else None
    pending_latest = []
    if latest_run:
        pending_latest = [
            approval
            for approval in runtime_service.list_approvals_for_run(latest_run.run_id)
            if approval.status.value == "pending"
        ]

    service_action_title, service_action_body = _friendly_next_action(next_action)
    if workflow.status.value == "waiting_human" and workflow.human_prompt:
        action_title = "回答智能体问题"
        action_body = "下方会出现问题输入框。填写答案后点击提交回答，工作流才会继续。"
    elif pending_latest:
        action_title = "处理工具审批"
        action_body = "检查需要权限卡片里的文件路径和内容。确认无误后点击本次批准。"
    elif workflow.status.value == "waiting_checkpoint":
        action_title = "做文章阶段决策"
        action_body = "在 Review Decision 中选择继续、重写或拒绝。"
    elif workflow.status.value == "failed":
        action_title = "查看失败原因并重试"
        action_body = "先看错误信息；如果只是临时失败，点击 Retry Failed Step。"
    elif workflow.status.value == "stepping":
        action_title = "等待后台步骤完成"
        action_body = "可以打开 Live refresh。若提示 worker 不存在，再点击 Recover Stale Step。"
    elif workflow.latest_run_id is None:
        action_title = "启动第一个步骤"
        action_body = "点击继续到需要我处理。若文章简报缺失，建议从工作台新建一个完整任务。"
    elif workflow.status.value == "completed":
        action_title = "查看最终产物"
        action_body = "到产物区查看 final 或最新草稿，并确认是否需要发布或更新导航。"
    elif next_action is not None:
        action_title = service_action_title
        action_body = service_action_body
    else:
        action_title = "继续工作流"
        action_body = "点击继续到需要我处理，自动推进到下一个需要你输入或审批的位置。"

    st.markdown(
        f"""
        <div class="af-callout">
          <strong>现在该做什么：{action_title}</strong>
          {action_body}
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ------------------------------------------------------------------
    # Workflow Overview
    # ------------------------------------------------------------------
    st.subheader("工作流地图")
    map_cols = st.columns(4)
    steps = [
        ("1", "定位", "确认主题、读者、边界"),
        ("2", "生成", "Writer 输出初稿/重写稿"),
        ("3", "把关", "Reviewer 与 Fact-Checker"),
        ("4", "定稿", "生成 final 并更新消费路径"),
    ]
    for col, (idx, title, body) in zip(map_cols, steps):
        col.markdown(
            f'<div class="af-step"><small>Step {idx}</small><strong>{title}</strong><span class="af-muted">{body}</span></div>',
            unsafe_allow_html=True,
        )

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("状态", workflow.status.value)
    col2.metric("阶段", workflow.stage.value)
    col3.metric("轮次", workflow.round)
    col4.metric("下一智能体", (next_action.agent if next_action else None) or workflow.current_agent or "无")
    st.markdown(
        f"""
        <div class="af-callout">
          <strong>现在发生了什么</strong>
          {_friendly_status(workflow.status.value)} {_friendly_stage(workflow.stage.value, next_action)}
          <div class="af-muted">工作流 ID：{workflow.workflow_run_id} · 澄清轮次：{workflow.clarification_round}/{workflow.max_clarification_rounds}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ------------------------------------------------------------------
    # Blocked / Failed reason
    # ------------------------------------------------------------------
    if workflow.status.value == "blocked":
        st.error("工作流已阻塞")
        if workflow.last_blocked_reason:
            st.text(f"原因：{workflow.last_blocked_reason}")
        elif workflow.run_history:
            last_entry = workflow.run_history[-1]
            st.text(f"最后一个智能体：{last_entry.agent}")
        if workflow.latest_run_id:
            run = runtime_service.get_run(workflow.latest_run_id)
            if run and run.last_error:
                st.text(f"最后错误：{run.last_error}")
    elif workflow.status.value == "failed":
        st.error("工作流失败")
        if workflow.last_blocked_reason:
            st.text(f"原因：{workflow.last_blocked_reason}")
        if workflow.latest_run_id:
            run = runtime_service.get_run(workflow.latest_run_id)
            if run and run.last_error:
                st.text(f"最后错误：{run.last_error}")
    elif workflow.status.value == "stepping":
        st.info(f"工作流步骤正在运行：{workflow.current_agent or workflow.stage.value}")
        if not step_executor.is_running(selected_slug):
            recovered = recover_stale_workflow_step(DEFAULT_RUNTIME_BASE, selected_slug)
            if recovered and recovered.status.value != "stepping":
                st.info("检测到无活跃 worker，已自动恢复卡住的步骤状态。")
                st.rerun()
            else:
                st.warning(
                    "这个工作流被标记为正在执行步骤，但当前进程里没有活跃 worker。"
                    "应用可能在执行过程中重启过。"
                )
        if workflow.latest_run_id:
            run = runtime_service.get_run(workflow.latest_run_id)
            if run:
                st.caption(f"最新运行：{run.run_id}（{run.status.value}）")

    # Timestamps.
    col1, col2 = st.columns(2)
    with col1:
        st.caption(f"创建时间：{workflow.created_at.strftime('%Y-%m-%d %H:%M:%S')}")
    with col2:
        st.caption(f"更新时间：{workflow.updated_at.strftime('%Y-%m-%d %H:%M:%S')}")

    # ------------------------------------------------------------------
    # Action buttons
    # ------------------------------------------------------------------
    st.divider()
    st.subheader("下一步操作")
    if guided_mode:
        st.caption("优先点左侧主按钮。右侧按钮用于刷新、单步检查或删除任务。")

    user_input = ""
    if next_action and next_action.action_type == "run_agent" and input_data:
        user_input = input_data.raw_idea

    # Check if provider is configured.
    from app.llm.openai_compatible import is_provider_configured
    provider_ok = is_provider_configured()

    if not provider_ok:
        st.warning("大模型提供方未配置。运行前请打开设置并配置 AFPY_LLM_API_KEY。")
        step_disabled = True
    else:
        step_disabled = workflow.status.value in (
            "completed",
            "failed",
            "blocked",
            "stepping",
            "waiting_checkpoint",
            "waiting_approval",
        )

    if workflow.status.value == "waiting_checkpoint":
        st.info("当前正在等待人工决策。请先在下方「评审决策」里提交处理方式，然后再点击执行按钮。")

    col1, col2, col3, col4 = st.columns([1.35, 1, 0.9, 0.9])
    with col1:
        if st.button(
            "继续到需要我处理",
            disabled=step_disabled,
            key=f"workflow_run_next_step_{selected_slug}",
            help="自动推进工作流，直到需要你回答问题、审批文件写入、做评审决策或流程结束。",
        ):
            try:
                updated = step_executor.start_step(
                    selected_slug,
                    user_input,
                    input_data,
                    run_until_input=True,
                )
                if updated:
                    st.success("工作流已启动。")
                    st.rerun()
            except ValueError as e:
                st.error(f"错误：{e}")

    with col2:
        if workflow.status.value == "failed":
            if st.button(
                "重试",
                disabled=not provider_ok,
                key=f"workflow_retry_failed_step_{selected_slug}",
                help="重新执行刚才失败的步骤。",
            ):
                try:
                    workflow_service.retry_failed_workflow(selected_slug)
                    st.rerun()
                except ValueError as e:
                    st.error(f"错误：{e}")
        elif workflow.status.value == "stepping" and not step_executor.is_running(selected_slug):
            if st.button(
                "标记卡住步骤为失败",
                key=f"workflow_recover_stale_step_{selected_slug}",
                help="当前页面重启后，后台 worker 可能已经不在了。点击后把这个卡住的步骤标记为失败，再决定是否重试。",
            ):
                try:
                    workflow_service.fail_stepping_workflow(
                        selected_slug,
                        "Workflow step worker is not running. The app may have restarted during execution.",
                    )
                    st.rerun()
                except ValueError as e:
                    st.error(f"错误：{e}")
        elif st.button(
            "只执行一步",
            disabled=step_disabled,
            key=f"workflow_step_once_{selected_slug}",
            help="只执行下一个智能体步骤。适合调试或想逐步检查产物时使用。",
        ):
            try:
                step_executor.start_step(
                    selected_slug,
                    user_input,
                    input_data,
                    run_until_input=False,
                )
                st.rerun()
            except ValueError as e:
                st.error(f"错误：{e}")

    with col3:
        if st.button(
            "更新状态",
            key=f"workflow_refresh_{selected_slug}",
            help="重新加载当前工作流状态。",
        ):
            st.rerun()

    with col4:
        if st.button(
            "删除工作流",
            disabled=workflow.status.value in ("running", "stepping"),
            key=f"workflow_delete_{selected_slug}",
            help="删除当前文章工作流记录。运行中不能删除。",
        ):
            if workflow_service.delete_workflow(selected_slug):
                st.success("已删除工作流")
                st.rerun()

    # ------------------------------------------------------------------
    # Current Run
    # ------------------------------------------------------------------
    if workflow.latest_run_id:
        run = latest_run
        if run:
            st.divider()
            st.subheader("当前任务")
            st.caption("这是当前智能体正在做的具体任务；普通用户只需要处理这里出现的问题或审批。")
            if debug_mode:
                st.caption(f"最新运行 ID：{run.run_id}")
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("运行状态", run.status.value)
            c2.metric("智能体", run.agent_name)
            c3.metric("事件数", len(runtime_service.get_events(run.run_id)))
            elapsed_seconds = int(
                (datetime.now(timezone.utc) - run.created_at).total_seconds()
            )
            c4.metric("已运行秒数", elapsed_seconds)
            st.caption(f"运行更新时间：{run.updated_at.strftime('%H:%M:%S')}")

            approvals = runtime_service.list_approvals_for_run(run.run_id)
            pending = [approval for approval in approvals if approval.status.value == "pending"]
            if run.agent_name == "intent_clarifier":
                _render_intent_gate_status(
                    workflow_service,
                    runtime_service,
                    step_executor,
                    workflow,
                    run,
                    pending,
                )
            if pending:
                st.warning(f"有 {len(pending)} 个审批需要处理，工作流才能继续。")
                st.caption(
                    "审批是工具权限，通常用于写文件。它和回答智能体问题是两件事。"
                )
                if debug_mode:
                    st.caption("待处理 approval_id：" + ", ".join(a.approval_id for a in pending))
                for approval in pending:
                    render_approval_review_card(
                        approval,
                        runtime_service,
                        key_prefix=f"workflow_run_approval_{approval.approval_id}",
                        on_approved=lambda _approval: _continue_workflow_until_input(
                            selected_slug=selected_slug,
                            workflow_service=workflow_service,
                            runtime_service=runtime_service,
                            step_executor=step_executor,
                        )
                        if auto_continue_after_interaction
                        else None,
                    )

            if run.status.value == "waiting_human":
                render_human_input_card(
                    run,
                    runtime_service,
                    key_prefix=f"workflow_human_input_{run.run_id}",
                )

            if workflow.status.value == "waiting_human" and workflow.human_prompt:
                st.warning("智能体需要你的回答，工作流才能继续。")
                st.text_area(
                    "智能体问题",
                    value=workflow.human_prompt,
                    height=220,
                    disabled=True,
                    key=f"workflow_agent_question_{selected_slug}",
                )
                answer = st.text_area(
                    "你的回答",
                    height=140,
                    key=f"workflow_agent_answer_{selected_slug}",
                    placeholder="回答澄清问题。答案会发送给下一次定位运行。",
                )
                if st.button(
                    "提交回答",
                    disabled=not answer.strip(),
                    key=f"workflow_send_agent_answer_{selected_slug}",
                ):
                    workflow_service.submit_workflow_human_answer(selected_slug, answer)
                    st.rerun()

            if run.current_step:
                with st.expander("当前工具调用", expanded=debug_mode or bool(pending)):
                    render_payload(run.current_step, key_prefix=f"workflow_run_step_{run.run_id}")

            events = runtime_service.get_events(run.run_id)
            cursor_key = f"workflow_event_cursor_{run.run_id}"
            last_seen = int(st.session_state.get(cursor_key, 0))
            new_events = max(0, len(events) - last_seen)
            st.session_state[cursor_key] = len(events)
            if events:
                with st.expander("最近事件", expanded=debug_mode):
                    if new_events > 0:
                        st.info(f"新增 {new_events} 个事件")
                    for event in reversed(events[-5:]):
                        st.caption(f"{event.timestamp.strftime('%H:%M:%S')} - {event.event_type}")

            if run.status.value == "running" and events:
                latest = events[-1]
                if latest.event_type == "llm.request.started":
                    timeout_v = latest.payload.get("timeout_seconds")
                    timeout_connect_v = latest.payload.get("timeout_connect_seconds")
                    timeout_read_v = latest.payload.get("timeout_read_seconds")
                    timeout_write_v = latest.payload.get("timeout_write_seconds")
                    timeout_pool_v = latest.payload.get("timeout_pool_seconds")
                    retries_v = latest.payload.get("max_retries")
                    attempts_v = latest.payload.get("max_attempts")
                    stream_v = latest.payload.get("stream_enabled")
                    backoff_v = latest.payload.get("retry_backoff_seconds")
                    st.info(
                        "大模型请求进行中 | "
                        f"timeout={timeout_v}s(connect={timeout_connect_v}s, "
                        f"read={timeout_read_v}s, write={timeout_write_v}s, pool={timeout_pool_v}s) "
                        f"retries={retries_v} attempts={attempts_v} "
                        f"stream={stream_v} backoff={backoff_v}s"
                    )
            if run.status.value == "waiting_human" and events:
                latest = events[-1]
                if (
                    latest.event_type == "approval.resume.completed"
                    and run.agent_name == "intent_clarifier"
                    and workflow.stage.value == "idea_received"
                ):
                    st.warning(
                        "审批恢复成功，但恢复后的定位运行正在等待人工澄清。"
                        "你回答下面的智能体问题后，研究阶段才会开始。"
                    )

    else:
        st.divider()
        st.subheader("当前任务")
        st.info("这个工作流还没有创建运行记录。")
        st.caption(
            "请从继续到需要我处理开始。第一个智能体启动后，这里会显示状态、审批、问题和最近事件。"
        )

    # ------------------------------------------------------------------
    # Checkpoint Resolution Panel
    # ------------------------------------------------------------------
    if workflow.status.value == "waiting_checkpoint" and workflow.active_checkpoint_id:
        st.divider()
        st.subheader("评审决策")
        checkpoint = bootstrap.checkpoint_service.load_checkpoint(workflow.active_checkpoint_id)
        if checkpoint:
            st.info(checkpoint_label(checkpoint.reason))
            st.caption("这里是文章流程里的人工决策，不是工具审批。提交后再点击「只执行一步」或「继续到需要我处理」。")
            st.text_area(
                "决策提示",
                value=checkpoint.prompt,
                disabled=True,
                height=120,
                key=f"checkpoint_prompt_{selected_slug}",
            )
            if debug_mode:
                st.caption(f"阶段：{checkpoint.stage.value}，轮次：{checkpoint.round}")

            resolution_options = list(allowed_resolutions(checkpoint.reason))

            resolution = st.selectbox(
                "处理方式",
                options=resolution_options,
                format_func=lambda value: {
                    "continue": "continue - 批准并继续",
                    "rewrite": "rewrite - 进入下一轮重写",
                    "reject": "reject - 拒绝/停止",
                }.get(value, value),
                key=f"checkpoint_resolution_{selected_slug}",
            )
            feedback = st.text_area(
                "反馈（选填）",
                key=f"checkpoint_feedback_{selected_slug}",
                max_chars=500,
            )

            if st.button(
                "提交决策并继续",
                key=f"checkpoint_submit_resolution_{selected_slug}",
                help="提交文章流程决策后，自动继续推进，直到再次需要你处理。",
            ):
                try:
                    updated = workflow_service.resolve_checkpoint(
                        selected_slug,
                        resolution,
                        feedback.strip() or None,
                    )
                    continued = (
                        _continue_workflow_until_input(
                            selected_slug=selected_slug,
                            workflow_service=workflow_service,
                            runtime_service=runtime_service,
                            step_executor=step_executor,
                        )
                        if auto_continue_after_interaction
                        else False
                    )
                    if continued:
                        st.success("检查点已处理，工作流已继续。")
                    elif auto_continue_after_interaction:
                        st.success("检查点已处理。")
                    else:
                        st.success("检查点已处理。当前是手动推进模式，请按需点击继续。")
                    st.rerun()
                except ValueError as e:
                    st.error(f"错误：{e}")

    # ------------------------------------------------------------------
    # Contract & Diagnostics (M6)
    # ------------------------------------------------------------------
    st.divider()
    st.subheader("合同与诊断")
    st.caption("当前轮次的合同、验证结果、评审/事实核验失败项和模型信息。")

    # Contract summary
    try:
        contract_data = workflow_service._article_store.read_contract(selected_slug, workflow.round)
    except Exception:
        contract_data = None

    if contract_data:
        with st.expander(f"合同 (round {workflow.round})", expanded=False):
            st.json(contract_data)
    else:
        st.info(f"当前轮次 (round {workflow.round}) 还没有合同。")

    # Plan validation result
    try:
        validation = workflow_service._article_store.read_plan_validation_for_article_round(
            selected_slug, workflow.round
        )
    except Exception:
        validation = None

    if validation:
        verdict = validation.get("verdict", "UNKNOWN")
        if verdict == "PASS":
            st.success(f"计划验证通过 (round {workflow.round}, attempt {workflow.plan_validation_round})")
        else:
            st.error(f"计划验证失败 (round {workflow.round}, attempt {workflow.plan_validation_round})")
        failed_items = validation.get("failed_items", [])
        if failed_items:
            st.caption("验证失败项：")
            for item in failed_items:
                st.text(f"- [{item.get('severity', 'unknown')}] {item.get('id', '?')}: {item.get('reason', '')}")
    elif contract_data:
        st.info("合同已生成，等待计划验证。")

    # Review failed items
    try:
        review_structured = workflow_service._article_store.read_structured_review_result(
            selected_slug, workflow.round
        )
    except Exception:
        review_structured = None

    if review_structured:
        verdict = review_structured.get("verdict", "UNKNOWN")
        score = review_structured.get("score")
        score_str = f" (得分: {score})" if score is not None else ""
        if verdict == "PASS":
            st.success(f"评审通过{score_str}")
        else:
            st.error(f"评审不通过{score_str}")
        failed_items = review_structured.get("failed_items", [])
        if failed_items:
            st.caption("评审失败项：")
            for item in failed_items:
                st.text(
                    f"- [{item.get('severity', 'unknown')}] {item.get('id', '?')}: "
                    f"{item.get('reason', '')}"
                )
                if item.get("rewrite_instruction"):
                    st.caption(f"  重写指引: {item['rewrite_instruction']}")

    # Fact-check failed items
    try:
        fact_structured = workflow_service._article_store.read_structured_fact_check_result(
            selected_slug, workflow.round
        )
    except Exception:
        fact_structured = None

    if fact_structured:
        risk = fact_structured.get("risk_level", "unknown")
        required_rewrite = bool(fact_structured.get("required_rewrite", False))
        if risk == "low" and not required_rewrite:
            st.success(f"事实核验风险: {risk}")
        else:
            st.warning(f"事实核验风险: {risk} (需要重写: {required_rewrite})")
        failed_items = fact_structured.get("failed_items", [])
        if failed_items:
            st.caption("事实核验失败项：")
            for item in failed_items:
                st.text(
                    f"- [{item.get('risk', 'unknown')}] {item.get('id', '?')}: "
                    f"{item.get('reason', '')}"
                )

    # Model info from latest run history
    if workflow.run_history:
        latest = workflow.run_history[-1]
        st.caption(f"最新运行智能体: {latest.agent} · round {latest.round}")

    # ------------------------------------------------------------------
    # Artifacts
    # ------------------------------------------------------------------
    st.divider()
    st.subheader("产物")
    st.caption("这里展示已经生成的定位、草稿、评审、事实核验或定稿内容。")

    artifacts = workflow_service.list_artifacts(selected_slug)
    if artifacts:
        for artifact in artifacts:
            round_str = f" (round {artifact.round})" if artifact.round else ""
            expanded = debug_mode or (not compact_mode and artifact.artifact_type in {"final", "draft", "intent"})
            with st.expander(f"{artifact.artifact_type}: {artifact.file_name}{round_str}", expanded=expanded):
                try:
                    content = workflow_service.read_artifact(
                        selected_slug,
                        artifact.artifact_type,
                        artifact.round,
                    )
                    st.markdown(content)
                except FileNotFoundError:
                    st.warning(f"找不到产物文件：{artifact.file_name}")
                except Exception as e:
                    st.error(f"读取产物失败：{e}")
    else:
        st.info("还没有产物。请先执行第一个步骤生成产物。")

    # ------------------------------------------------------------------
    # Run history
    # ------------------------------------------------------------------
    st.divider()
    if workflow.run_history:
        st.subheader("运行历史")
        st.caption("历史记录用于确认每个智能体何时生成过哪些产物。")
        for entry in reversed(workflow.run_history):
            with st.expander(
                f"{entry.agent} - {entry.stage.value} (round {entry.round})",
                expanded=debug_mode,
            ):
                st.text(f"智能体：{entry.agent}")
                st.text(f"阶段：{entry.stage.value}")
                st.text(f"轮次：{entry.round}")
                st.text(f"Run ID: {entry.run_id}")
                st.text(f"Session ID: {entry.session_id}")
                st.text(f"时间：{entry.created_at.strftime('%Y-%m-%d %H:%M:%S')}")
                if entry.produced_artifacts:
                    st.text("生成的产物：")
                    for a in entry.produced_artifacts:
                        st.text(f"  - {a}")

    if live_mode and workflow.status.value in ("running", "stepping"):
        st.caption(f"{refresh_interval} 秒后自动刷新...")
        time.sleep(refresh_interval)
        st.rerun()


def _render_intent_gate_status(
    workflow_service,
    runtime_service,
    step_executor,
    workflow,
    run,
    pending,
) -> None:
    """Explain why intent clarification is or is not shown as an Agent Question."""
    feedback_key = f"intent_gate_feedback_{workflow.slug}"
    feedback = st.session_state.pop(feedback_key, None)
    if feedback:
        level = feedback.get("level", "info")
        message = feedback.get("message", "")
        if level == "success":
            st.success(message)
        elif level == "error":
            st.error(message)
        else:
            st.info(message)

    pending_intent_write = None
    for approval in pending:
        path = str(approval.payload.get("path") or "")
        title = approval.title.lower()
        if approval.scope.value == "fs_write" and ("intent" in path.lower() or "intent" in title):
            pending_intent_write = approval
            break

    with st.expander("智能体问题诊断", expanded=bool(pending_intent_write)):
        st.text_input(
            "工作流状态",
            value=workflow.status.value,
            disabled=True,
            key=f"intent_gate_wf_status_{workflow.slug}",
        )
        st.text_input(
            "工作流阶段",
            value=workflow.stage.value,
            disabled=True,
            key=f"intent_gate_wf_stage_{workflow.slug}",
        )
        st.text_input(
            "运行状态",
            value=run.status.value,
            disabled=True,
            key=f"intent_gate_run_status_{run.run_id}",
        )
        if pending_intent_write:
            st.info(
                "定位澄清器已经生成内容，正在等待 fs_write 审批。"
                "请在这里回答澄清问题；答案保存后，界面会批准这次定位写入。"
            )
            content = str(
                pending_intent_write.payload.get("content")
                or pending_intent_write.payload.get("content_preview")
                or ""
            )
            prompt = extract_intent_clarification_prompt(content)
            if prompt:
                st.warning("在待审批的文件写入中检测到了澄清问题。")
                metadata = extract_intent_protocol_metadata(content)
                if metadata:
                    st.info(
                        "澄清状态："
                        f"intent_status={metadata.get('intent_status')}, "
                        f"can_proceed={metadata.get('can_proceed')}, "
                        f"round={workflow.clarification_round}/{workflow.max_clarification_rounds}"
                    )
                st.text_area(
                    "检测到的智能体问题",
                    value=prompt,
                    height=200,
                    disabled=True,
                    key=f"intent_gate_detected_{pending_intent_write.approval_id}",
                )
                options = extract_intent_options(content)
                selected_option = None
                if options:
                    option_labels = []
                    label_to_id: dict[str, str] = {}
                    for option in options:
                        label = f"{option['id']}: {option['title']}"
                        if option.get("tradeoff"):
                            label = f"{label} | {option['tradeoff']}"
                        option_labels.append(label)
                        label_to_id[label] = option["id"]
                    recommended_id = extract_recommended_option_id(content)
                    default_idx = 0
                    if recommended_id:
                        for i, option in enumerate(options):
                            if option["id"] == recommended_id:
                                default_idx = i
                                break
                    selected_label = st.radio(
                        "推荐方向",
                        options=option_labels,
                        index=default_idx,
                        key=f"intent_gate_pending_option_{pending_intent_write.approval_id}",
                    )
                    selected_option = label_to_id.get(selected_label)
                answer = st.text_area(
                    "你的回答",
                    height=140,
                    key=f"intent_gate_pending_answer_{pending_intent_write.approval_id}",
                    placeholder="用自然语言回答问题。也可以先选择上方推荐方向。",
                )
                if st.button(
                    "提交澄清回答",
                    disabled=not (answer.strip() or selected_option),
                    key=f"intent_gate_pending_send_{pending_intent_write.approval_id}",
                ):
                    try:
                        workflow_service.submit_detected_intent_answer(
                            workflow.slug,
                            prompt,
                            answer,
                            selected_option_id=selected_option,
                        )
                        runtime_service.resolve_approval(
                            pending_intent_write.approval_id,
                            ApprovalStatus.APPROVED_ONCE,
                            "Use saved clarification answer and continue intent flow.",
                        )
                        st.session_state[feedback_key] = {
                            "level": "success",
                            "message": (
                                "澄清回答已提交，审批已处理。定位流程已自动继续。"
                            ),
                        }
                    except Exception as exc:
                        st.session_state[feedback_key] = {
                            "level": "error",
                            "message": f"提交澄清回答失败：{exc}",
                        }
                    st.rerun()
            else:
                st.caption("待审批载荷中没有检测到澄清标记。")
        elif workflow.status.value == "waiting_human" and workflow.human_prompt:
            st.success("定位闸门已将定位输出转换为智能体问题。")
        elif run.status.value == "completed":
            prompt = None
            try:
                intent_content = workflow_service.read_artifact(workflow.slug, "intent")
                prompt = extract_intent_clarification_prompt(intent_content)
            except FileNotFoundError:
                prompt = None

            if prompt:
                st.warning(
                    "最新定位运行已完成，持久化的定位内容里包含澄清问题。"
                    "请在这里回答。"
                )
                metadata = extract_intent_protocol_metadata(intent_content)
                if metadata:
                    st.info(
                        "澄清状态："
                        f"intent_status={metadata.get('intent_status')}, "
                        f"can_proceed={metadata.get('can_proceed')}, "
                        f"round={workflow.clarification_round}/{workflow.max_clarification_rounds}"
                    )
                st.text_area(
                    "检测到的智能体问题",
                    value=prompt,
                    height=200,
                    disabled=True,
                    key=f"intent_gate_completed_prompt_{run.run_id}",
                )
                options = extract_intent_options(intent_content)
                selected_option = None
                if options:
                    option_labels = []
                    label_to_id: dict[str, str] = {}
                    for option in options:
                        label = f"{option['id']}: {option['title']}"
                        if option.get("tradeoff"):
                            label = f"{label} | {option['tradeoff']}"
                        option_labels.append(label)
                        label_to_id[label] = option["id"]
                    recommended_id = extract_recommended_option_id(intent_content)
                    default_idx = 0
                    if recommended_id:
                        for i, option in enumerate(options):
                            if option["id"] == recommended_id:
                                default_idx = i
                                break
                    selected_label = st.radio(
                        "推荐方向",
                        options=option_labels,
                        index=default_idx,
                        key=f"intent_gate_completed_option_{run.run_id}",
                    )
                    selected_option = label_to_id.get(selected_label)
                answer = st.text_area(
                    "你的回答",
                    height=140,
                    key=f"intent_gate_completed_answer_{run.run_id}",
                    placeholder="回答检测到的定位澄清问题。",
                )
                if st.button(
                    "提交回答",
                    disabled=not (answer.strip() or selected_option),
                    key=f"intent_gate_completed_send_{run.run_id}",
                ):
                    try:
                        workflow_service.submit_detected_intent_answer(
                            workflow.slug,
                            prompt,
                            answer,
                            selected_option_id=selected_option,
                        )
                        input_data = workflow_service.get_workflow_input(workflow.slug)
                        step_executor.start_step(
                            workflow.slug,
                            user_input="",
                            article_input=input_data,
                            run_until_input=True,
                        )
                        st.session_state[feedback_key] = {
                            "level": "success",
                            "message": "回答已提交。定位澄清器已开始重新运行。",
                        }
                    except Exception as exc:
                        st.session_state[feedback_key] = {
                            "level": "error",
                            "message": f"提交回答失败：{exc}",
                        }
                    st.rerun()
            else:
                st.caption("最新定位运行已完成。如果没有看到智能体问题，说明没有检测到澄清标记。")
        else:
            st.caption("定位闸门会在当前定位运行结束后执行。")


if __name__ == "__main__":
    from app.ui.main import _apply_global_style

    _apply_global_style()
    st.title("文章工坊")
    render()
