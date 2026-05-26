"""Acceptance test for M45-T003: step workflow passes raw idea to first agent.

test_id: M45-T003
public_entrypoint: WorkflowService.step_workflow
"""

from pathlib import Path
from typing import Any

from app.llm.base import LLMProvider, Message, ModelTurnResult, ToolCall
from app.runtime.bootstrap import RuntimeBootstrap
from app.service.workflow_service import WorkflowService
from app.storage.workflow_store import WorkflowStore
from app.workflows.article.input import ArticleWorkflowInput
from app.workflows.article.models import ArticleStage
from dataclasses import replace


class FakeProvider(LLMProvider):
    """Provider that records model input and completes without tool calls."""

    def __init__(self) -> None:
        self.messages: list[Message] = []
        self.model: str | None = None
        self.calls: list[list[Message]] = []
        self.response = "ok"

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str | None = None,
    ) -> ModelTurnResult:
        self.messages = messages
        self.calls.append(messages)
        self.model = model
        return ModelTurnResult(assistant_message=self.response, stop_reason="completed")


def test_step_workflow_passes_raw_idea_to_first_agent(tmp_path: Path):
    """首次 step 必须把持久化 raw_idea 传给 intent_clarifier。"""
    provider = FakeProvider()
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    workflow_service = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    )
    input_data = ArticleWorkflowInput(
        slug="raw-idea-flow",
        raw_idea="写一篇关于 AI 工程验收的文章",
        target_reader="AI 工程师",
    )
    workflow_service.create_workflow(input_data)

    workflow = workflow_service.get_workflow("raw-idea-flow")
    assert workflow is not None

    updated = bootstrap.orchestrator.step(
        workflow,
        input_data.raw_idea,
        input_data,
    )

    session_id = updated.session_index["intent_clarifier"]
    messages = bootstrap.session_manager.get_messages(session_id)
    assert messages[0]["role"] == "user"
    assert input_data.raw_idea in messages[0]["content"]
    assert provider.messages[0].role == "system"
    assert provider.model is None


def test_later_agent_step_gets_non_empty_context_when_user_input_is_empty(tmp_path: Path):
    """后续 agent 即使没有显式 user_input，也不能向 provider 发送空 user message。"""
    provider = FakeProvider()
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    input_data = ArticleWorkflowInput(
        slug="writer-flow",
        raw_idea="写一篇关于 AI Agent 自我进化的文章",
        target_reader="AI 工程师",
    )
    workflow = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    ).create_workflow(input_data)
    workflow = replace(workflow, stage=ArticleStage.PLAN_READY)

    bootstrap.orchestrator.step(
        workflow,
        "",
        input_data,
    )

    user_messages = [message for message in provider.messages if message.role == "user"]
    assert user_messages
    assert user_messages[0].content.strip()
    assert "Run agent: planner" in user_messages[0].content
    assert input_data.raw_idea in user_messages[0].content


def test_checkpoint_feedback_is_passed_to_next_agent_run(tmp_path: Path):
    """用户在 checkpoint 中填写的反馈必须进入下一次 agent run 的 user message。"""
    provider = FakeProvider()
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    input_data = ArticleWorkflowInput(
        slug="feedback-flow",
        raw_idea="写一篇关于 AI Agent 记忆机制的文章",
    )
    workflow = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    ).create_workflow(input_data)
    workflow = replace(
        workflow,
        stage=ArticleStage.PLAN_READY,
        human_feedback="请聚焦工程实现，不要写成科普。",
    )

    updated = bootstrap.orchestrator.step(
        workflow,
        "",
        input_data,
    )

    user_messages = [message for message in provider.messages if message.role == "user"]
    assert user_messages
    assert "Human feedback from the previous checkpoint" in user_messages[0].content
    assert "请聚焦工程实现，不要写成科普。" in user_messages[0].content
    assert updated.human_feedback is None


def test_unclear_intent_output_becomes_workflow_agent_question(tmp_path: Path):
    """普通 assistant 输出中的 unclear 澄清问题应变成 workflow-level Agent Question。"""
    provider = FakeProvider()
    provider.response = "## 当前仍不清楚的地方\n\n1. 目标读者是谁？\n\n## 是否可以进入 Research\n\n`unclear`"
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    input_data = ArticleWorkflowInput(
        slug="unclear-flow",
        raw_idea="写一篇关于 Agent 自我进化的文章",
    )
    workflow = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    ).create_workflow(input_data)

    updated = bootstrap.orchestrator.step(
        workflow,
        input_data.raw_idea,
        input_data,
    )

    assert updated.status.value == "waiting_human"
    assert updated.stage.value == "idea_received"
    assert updated.human_prompt is not None
    assert "目标读者是谁" in updated.human_prompt


def test_structured_intent_clarification_output_becomes_agent_question(tmp_path: Path):
    """结构化 intent_status/can_proceed 输出应稳定触发 Agent Question。"""
    provider = FakeProvider()
    provider.response = """
intent_status: needs_clarification
can_proceed: false
questions:
- 目标读者是开发者、产品经理还是泛读者？
- 文章希望偏实战还是原理综述？
"""
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    input_data = ArticleWorkflowInput(
        slug="structured-clarification-flow",
        raw_idea="写一篇关于 Agent 自我进化的文章",
    )
    workflow = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    ).create_workflow(input_data)

    updated = bootstrap.orchestrator.step(workflow, input_data.raw_idea, input_data)

    assert updated.status.value == "waiting_human"
    assert updated.human_prompt is not None
    assert "目标读者" in updated.human_prompt
    assert "实战" in updated.human_prompt


def test_json_intent_clarification_output_becomes_agent_question(tmp_path: Path):
    """JSON 协议输出应直接解析 questions，而不是依赖关键词。"""
    provider = FakeProvider()
    provider.response = """
```json
{
  "status": "needs_clarification",
  "can_proceed": false,
  "questions": ["目标读者是谁？", "是否需要结合具体框架？"]
}
```
"""
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    input_data = ArticleWorkflowInput(
        slug="json-clarification-flow",
        raw_idea="写一篇关于 Agent 自我进化的文章",
    )
    workflow = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    ).create_workflow(input_data)

    updated = bootstrap.orchestrator.step(workflow, input_data.raw_idea, input_data)

    assert updated.status.value == "waiting_human"
    assert updated.human_prompt is not None
    assert "目标读者是谁" in updated.human_prompt
    assert "具体框架" in updated.human_prompt


def test_pending_intent_write_allows_submit_clarification_before_approval(tmp_path: Path):
    """intent fs_write 审批 pending 时，仍可先提交澄清答案。"""

    class PendingIntentWriteProvider(LLMProvider):
        def run_turn(
            self,
            messages: list[Message],
            tools: list[dict[str, Any]],
            model: str | None = None,
        ) -> ModelTurnResult:
            return ModelTurnResult(
                tool_calls=[
                    ToolCall(
                        call_id="intent-write-1",
                        tool_name="fs_write",
                        arguments={
                            "path": "intent.md",
                            "content": (
                                "intent_status: needs_clarification\n"
                                "can_proceed: false\n"
                                "questions:\n"
                                "- 目标读者是谁？\n"
                            ),
                        },
                    )
                ],
                stop_reason="tool_call",
            )

    provider = PendingIntentWriteProvider()
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    workflow_service = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    )
    input_data = ArticleWorkflowInput(
        slug="pending-clarification-flow",
        raw_idea="写一篇关于 agent 自我成长的文章",
    )
    workflow = workflow_service.create_workflow(input_data)

    stepped = bootstrap.orchestrator.step(
        workflow,
        input_data.raw_idea,
        input_data,
    )
    assert stepped.status.value == "running"
    assert stepped.stage.value == "idea_received"
    assert stepped.human_prompt is None

    updated = workflow_service.submit_detected_intent_answer(
        input_data.slug,
        "目标读者是谁？",
        "面向有 Python 基础的工程师。",
    )
    assert updated.status.value == "running"
    assert updated.stage.value == "idea_received"
    assert updated.human_prompt == "目标读者是谁？"
    assert updated.human_feedback == "面向有 Python 基础的工程师。"
