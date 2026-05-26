"""Acceptance test: intent clarification loops until all questions are clarified.

This test uses a realistic article input and verifies:
1) intent_clarifier asks follow-up questions,
2) user answers are fed back into subsequent intent runs,
3) workflow advances only after intent becomes clear.
"""

from pathlib import Path
from typing import Any

from app.llm.base import LLMProvider, Message, ModelTurnResult, ToolCall
from app.runtime.bootstrap import RuntimeBootstrap
from app.service.workflow_service import WorkflowService
from app.storage.workflow_store import WorkflowStore
from app.tools.base import ToolResult
from app.tools.web_search import WebSearchTool
from app.workflows.article.input import ArticleWorkflowInput


class ClarificationLoopProvider(LLMProvider):
    """Deterministic provider that requires two clarification rounds, then ready."""

    def __init__(self) -> None:
        self.turn = 0
        self.user_messages: list[str] = []

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str | None = None,
    ) -> ModelTurnResult:
        user_message = next((m.content for m in reversed(messages) if m.role == "user"), "")
        self.user_messages.append(user_message)
        self.turn += 1

        if self.turn == 1:
            return ModelTurnResult(
                assistant_message=(
                    "intent_status: needs_clarification\n"
                    "can_proceed: false\n"
                    "questions:\n"
                    "- 你希望文章类型是入门科普还是实战指南？\n"
                    "- 你最希望读者带走的一个核心实践是什么？\n"
                ),
                stop_reason="completed",
            )
        if self.turn == 2:
            return ModelTurnResult(
                assistant_message=(
                    "intent_status: needs_clarification\n"
                    "can_proceed: false\n"
                    "questions:\n"
                    "- 是否必须围绕 Claude Managed Agents 作为唯一主案例？\n"
                ),
                stop_reason="completed",
            )
        return ModelTurnResult(
            assistant_message=(
                "intent_status: ready\n"
                "can_proceed: true\n"
                "intent_summary: 已明确文章定位、读者与实践路径，可进入 research。"
            ),
            stop_reason="completed",
        )


class AlwaysClarificationProvider(LLMProvider):
    """Always asks clarification questions."""

    def __init__(self) -> None:
        self.user_messages: list[str] = []

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str | None = None,
    ) -> ModelTurnResult:
        user_message = next((m.content for m in reversed(messages) if m.role == "user"), "")
        self.user_messages.append(user_message)
        return ModelTurnResult(
            assistant_message=(
                "intent_status: needs_clarification\n"
                "can_proceed: false\n"
                "questions:\n"
                "- 请再确认目标读者。\n"
            ),
            stop_reason="completed",
        )


class AlwaysClarificationWithRecommendedProvider(LLMProvider):
    """Always asks clarification questions but provides recommended option."""

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str | None = None,
    ) -> ModelTurnResult:
        return ModelTurnResult(
            assistant_message=(
                "```json\n"
                "{\n"
                '  "protocol_version": "intent_v2",\n'
                '  "intent_status": "needs_clarification",\n'
                '  "can_proceed": false,\n'
                '  "questions": ["请再确认目标读者。"],\n'
                '  "options": [{"id": "A", "title": "入门科普", "tradeoff": "易读但深度浅"}],\n'
                '  "recommended_option_id": "A"\n'
                "}\n"
                "```\n"
            ),
            stop_reason="completed",
        )


class ClarificationThenResearchProvider(LLMProvider):
    """First asks structured clarification, then proceeds to intent and research."""

    def __init__(self) -> None:
        self.turn = 0
        self.user_messages: list[str] = []

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str | None = None,
    ) -> ModelTurnResult:
        self.turn += 1
        user_message = next((m.content for m in reversed(messages) if m.role == "user"), "")
        self.user_messages.append(user_message)

        if self.turn == 1:
            return ModelTurnResult(
                assistant_message=(
                    "```json\n"
                    "{\n"
                    '  "protocol_version": "intent_v2",\n'
                    '  "intent_status": "needs_clarification",\n'
                    '  "can_proceed": false,\n'
                    '  "questions": ["你希望文章偏入门还是偏实战？"],\n'
                    '  "options": [\n'
                    '    {"id": "A", "title": "入门科普", "tradeoff": "覆盖广但深度浅"},\n'
                    '    {"id": "B", "title": "工程实战", "tradeoff": "更贴近落地但篇幅更长"}\n'
                    "  ],\n"
                    '  "recommended_option_id": "B"\n'
                    "}\n"
                    "```"
                ),
                stop_reason="completed",
            )
        if self.turn == 2:
            return ModelTurnResult(
                assistant_message=(
                    "intent_status: ready\n"
                    "can_proceed: true\n"
                    "intent_summary: 方向已明确，进入 research。"
                ),
                stop_reason="completed",
            )
        return ModelTurnResult(
            assistant_message=(
                "# Research Notes\n\n"
                "- 收集一手资料\n"
                "- 给出最小落地步骤"
            ),
            stop_reason="completed",
        )


class IntentThenTooledResearchProvider(LLMProvider):
    """Intent ready first, then researcher calls web_search and writes research.md."""

    def __init__(self, slug: str) -> None:
        self.slug = slug
        self.turn = 0

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str | None = None,
    ) -> ModelTurnResult:
        self.turn += 1
        if self.turn == 1:
            return ModelTurnResult(
                assistant_message=(
                    "intent_status: ready\n"
                    "can_proceed: true\n"
                    "intent_summary: 方向明确，进入 research。"
                ),
                stop_reason="completed",
            )

        has_search_tool_result = any(m.role == "tool" and m.name == "web_search" for m in messages)
        if not has_search_tool_result:
            return ModelTurnResult(
                tool_calls=[
                    ToolCall(
                        call_id="web_search:0",
                        tool_name="web_search",
                        arguments={"query": "agent self improvement best practices"},
                    )
                ],
                stop_reason="tool_call",
            )
        return ModelTurnResult(
            assistant_message=(
                "# Research Memo\n\n"
                "结论摘要：可进入下一阶段。\n\n"
                "Sources:\n"
                "- [OpenAI News](https://openai.com/news/)\n"
            ),
            stop_reason="completed",
        )


def test_intent_clarification_loops_until_ready_with_realistic_article_input(tmp_path: Path):
    provider = ClarificationLoopProvider()
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    workflow_service = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    )
    input_data = ArticleWorkflowInput(
        slug="agent-self-growth-clarification-loop",
        raw_idea=(
            "agent的自我成长/agent也会自我学习，自我改进。那么时候会触发这个机制，"
            "目前在哪些场景下已有类似的操作，如果我想做的话，应该怎么去实践。"
            "给大家科普一下这部分内容，帮助初级ai应用开发者能够在开发过程中实践"
        ),
        target_reader="AI应用初级开发者",
        source_materials="https://claude.com/blog/new-in-claude-managed-agents",
    )
    workflow = workflow_service.create_workflow(input_data)

    # Round 1: first clarification required.
    workflow = bootstrap.orchestrator.step(workflow, input_data.raw_idea, input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "waiting_human"
    assert workflow.stage.value == "idea_received"
    assert workflow.human_prompt is not None
    assert "文章类型" in workflow.human_prompt

    workflow_service.submit_workflow_human_answer(
        input_data.slug,
        "请写成入门+实战导向，核心实践是给出可执行的触发机制与最小落地步骤。",
    )
    workflow = workflow_service.get_workflow(input_data.slug)
    assert workflow is not None

    # Round 2: still clarification required.
    workflow = bootstrap.orchestrator.step(workflow, "", input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "waiting_human"
    assert workflow.stage.value == "idea_received"
    assert workflow.human_prompt is not None
    assert "Claude Managed Agents" in workflow.human_prompt

    workflow_service.submit_workflow_human_answer(
        input_data.slug,
        "不是唯一案例，可以对比其他常见Agent模式，但主线放在Claude Managed Agents。",
    )
    workflow = workflow_service.get_workflow(input_data.slug)
    assert workflow is not None

    # Round 3: clarified and can proceed.
    workflow = bootstrap.orchestrator.step(workflow, "", input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "running"
    assert workflow.stage.value == "intent_ready"

    # Verify user answers are actually injected into subsequent runs.
    assert any("Human feedback from the previous checkpoint" in msg for msg in provider.user_messages[1:])
    assert any("可执行的触发机制与最小落地步骤" in msg for msg in provider.user_messages[1:])


def test_intent_clarification_exceed_max_rounds_with_feedback_autoproceeds(
    tmp_path: Path,
):
    provider = AlwaysClarificationProvider()
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    workflow_service = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    )
    input_data = ArticleWorkflowInput(
        slug="intent-max-rounds-checkpoint",
        raw_idea="测试澄清超限无推荐方向时进入 checkpoint。",
    )
    workflow = workflow_service.create_workflow(input_data)
    workflow.max_clarification_rounds = 2

    workflow = bootstrap.orchestrator.step(workflow, input_data.raw_idea, input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "waiting_human"

    workflow_service.submit_workflow_human_answer(input_data.slug, "补充说明1")
    workflow = workflow_service.get_workflow(input_data.slug)
    assert workflow is not None
    workflow = bootstrap.orchestrator.step(workflow, "", input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "waiting_human"

    workflow_service.submit_workflow_human_answer(input_data.slug, "补充说明2")
    workflow = workflow_service.get_workflow(input_data.slug)
    assert workflow is not None
    workflow = bootstrap.orchestrator.step(workflow, "", input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "running"
    assert workflow.stage.value == "intent_ready"
    assert workflow.active_checkpoint_id is None
    assert any("补充说明2" in msg for msg in provider.user_messages)


def test_intent_clarification_exceed_max_rounds_with_recommendation_autoproceeds(
    tmp_path: Path,
):
    provider = AlwaysClarificationWithRecommendedProvider()
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    workflow_service = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    )
    input_data = ArticleWorkflowInput(
        slug="intent-max-rounds-autoproceed",
        raw_idea="测试澄清超限有推荐方向时自动收敛。",
    )
    workflow = workflow_service.create_workflow(input_data)
    workflow.max_clarification_rounds = 2

    workflow = bootstrap.orchestrator.step(workflow, input_data.raw_idea, input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "waiting_human"

    workflow_service.submit_workflow_human_answer(input_data.slug, "补充说明1")
    workflow = workflow_service.get_workflow(input_data.slug)
    assert workflow is not None
    workflow = bootstrap.orchestrator.step(workflow, "", input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "waiting_human"

    workflow_service.submit_workflow_human_answer(input_data.slug, "补充说明2")
    workflow = workflow_service.get_workflow(input_data.slug)
    assert workflow is not None
    workflow = bootstrap.orchestrator.step(workflow, "", input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "running"
    assert workflow.stage.value == "intent_ready"
    assert workflow.human_feedback is not None
    assert "Auto-selected direction on max clarification round: A" in workflow.human_feedback


def test_minimal_e2e_workflow_intent_choice_answer_resume_to_research(tmp_path: Path):
    """最小端到端链路：workflow -> intent澄清 -> 选择推荐方向/回答 -> 恢复推进 -> research。"""
    provider = ClarificationThenResearchProvider()
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    workflow_service = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    )
    input_data = ArticleWorkflowInput(
        slug="minimal-e2e-intent-to-research",
        raw_idea="写一篇关于 agent 自我成长机制的文章。",
    )
    workflow = workflow_service.create_workflow(input_data)

    workflow = bootstrap.orchestrator.step(workflow, input_data.raw_idea, input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "waiting_human"
    assert workflow.stage.value == "idea_received"
    assert workflow.human_prompt is not None
    assert workflow.recommended_option_id == "B"

    workflow = workflow_service.submit_detected_intent_answer(
        input_data.slug,
        workflow.human_prompt,
        "",
        selected_option_id="B",
    )
    assert workflow.status.value == "running"
    assert workflow.selected_option_id == "B"
    assert workflow.human_feedback is not None
    assert "Selected direction: B" in workflow.human_feedback

    workflow = bootstrap.orchestrator.step(workflow, "", input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "running"
    assert workflow.stage.value == "intent_ready"

    workflow = bootstrap.orchestrator.step(workflow, "", input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.status.value == "running"
    assert workflow.stage.value == "research_ready"

    assert any("Selected direction: B" in msg for msg in provider.user_messages[1:])


def test_research_web_search_records_backend_and_sources(tmp_path: Path, monkeypatch):
    slug = "research-sources-kimi-builtin"
    provider = IntentThenTooledResearchProvider(slug=slug)

    def _fake_web_search(self, args: dict[str, Any]) -> ToolResult:
        return ToolResult(
            content=(
                "WEB_SEARCH_OK\n"
                "{\n"
                '  "query": "agent self improvement best practices",\n'
                '  "backend_used": "kimi_builtin",\n'
                '  "result_count": 1,\n'
                '  "results": [{"title":"OpenAI News","url":"https://openai.com/news/","snippet":null}]\n'
                "}\n\n"
                "Sources:\n"
                "- [OpenAI News](https://openai.com/news/)\n"
            )
        )

    monkeypatch.setattr(WebSearchTool, "execute", _fake_web_search)

    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    workflow_service = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    )
    input_data = ArticleWorkflowInput(
        slug=slug,
        raw_idea="验证research阶段包含来源与backend字段。",
    )
    workflow = workflow_service.create_workflow(input_data)

    workflow = bootstrap.orchestrator.step(workflow, input_data.raw_idea, input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.stage.value == "intent_ready"

    workflow = bootstrap.orchestrator.step(workflow, "", input_data)
    workflow_service.save_workflow_progress(workflow)
    assert workflow.stage.value == "research_ready"

    assert workflow.latest_run_id is not None
    run = bootstrap.state_store.load_run(workflow.latest_run_id)
    assert run is not None
    assert run.output_ref is not None
    assert "Sources:" in run.output_ref
    assert "https://openai.com/news/" in run.output_ref
    session_messages = bootstrap.session_manager.get_messages(run.session_id)
    web_tool_msgs = [m for m in session_messages if m.get("role") == "tool" and m.get("name") == "web_search"]
    assert web_tool_msgs, "expected web_search tool result in session history"
    assert '"backend_used": "kimi_builtin"' in str(web_tool_msgs[-1].get("content", ""))
