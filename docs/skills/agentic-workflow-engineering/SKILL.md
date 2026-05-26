---
name: agentic-workflow-engineering
description: Use when designing, reviewing, debugging, or refactoring agentic workflows, AI-assisted product flows, approval gates, state machines, tool-call loops, human-in-the-loop UX, or systems where model outputs can change application behavior. Helps prevent repeated bugs caused by ambiguous state, text-based decisions, unclear approval semantics, weak observability, and missing end-to-end tests.
---

# Agentic Workflow Engineering

Use this skill to design or review systems where an AI agent, workflow engine, UI, tool call, or human approval step drives state changes.

## When To Use

Use this skill when the task involves any of these:

- Workflow/run/approval state machines.
- Agent tool calls, function calls, or structured model outputs.
- Human-in-the-loop checkpoints, approval gates, review/fact-check gates, or retry loops.
- UI showing progress for background jobs, model calls, or approvals.
- Research/search/source-gathering pipelines.
- Repeated bugs where the user says something like "I clicked but nothing happened", "status is wrong", "it did not continue", or "why did it use old content".

## Core Rule

Do not treat the model's prose, button labels, latest event text, or UI copy as the source of truth for system behavior.

Prefer this order of truth:

1. Typed domain state.
2. Structured artifact fields.
3. Validated function-call or JSON-schema output.
4. Event log as evidence.
5. UI text only as display.

## Checklist

Before implementing or fixing behavior, identify these objects explicitly:

- Actor: user, agent, workflow, tool, background worker, or UI.
- State owner: which persisted object owns the truth.
- Trigger: what event or user action starts the transition.
- Decision input: which structured field decides the transition.
- Side effect: file write, API call, approval update, model call, or UI refresh.
- Recovery path: what happens after failure, retry, denial, or timeout.
- Observable evidence: which event/log/artifact proves it happened.
- Test path: which integration test locks the user-visible behavior.

## Debugging Discipline

For repeated bugs, do not patch from the symptom alone.

Use this sequence:

1. Observe: reproduce or inspect durable evidence for the exact failure.
2. Hypothesize: name the most likely boundary that owns the bug.
3. Test: add or run the smallest test that can prove the hypothesis.
4. Fix: change the owner boundary, not a downstream display workaround.
5. Verify: rerun the failing path and inspect logs/artifacts/UI state.
6. Document: record the new invariant if the issue can recur.

Stop and re-evaluate if two fixes in a row do not change the observed behavior. That usually means the source of truth or trigger boundary is wrong.

## State Machine Guidance

Use explicit states for every durable object.

Examples:

- Workflow: `running`, `waiting_human`, `waiting_checkpoint`, `completed`, `failed`.
- Run: `running`, `waiting_approval`, `waiting_human`, `completed`, `failed`.
- Approval: `pending`, `approved_once`, `approved_always`, `denied`.

Rules:

- UI displays state; it should not infer business progress from text.
- A transition should have one owner and one persisted write path.
- If a transition depends on model output, parse a structured artifact or function call.
- If a background job resumes after approval, persist the workflow state after resume.
- Avoid hidden coupling between latest event text and workflow state.

## Policy And Registry Pattern

When the same business meaning is needed by orchestrator, service, UI, and tests, define it once as a registry or policy module.

Use a policy module for:

- Checkpoint reasons, labels, allowed resolutions, and resolution side effects.
- Workflow statuses, terminal/interactable categories, and UI help text.
- Next-action types, button labels, and agent/stage display names.
- Artifact path/file-name rules.
- Approval status/scope labels when approval semantics expand.

Avoid this pattern:

- Orchestrator creates reason `x`.
- Service separately decides what `x` does.
- UI separately decides what `x` means and which options to show.
- Tests hardcode the same string in multiple places.

Preferred pattern:

1. Add the reason/type/path to one policy/helper.
2. Make orchestrator emit only registered values.
3. Make service apply behavior through the policy.
4. Make UI read label/options from the policy.
5. Add a coverage test that every enum value has a registered policy.

This is not cosmetic. It prevents bugs where backend state changes but UI choices, retry budgets, or labels remain stale.

## Recoverable Failure Design

Do not treat every failed validation as terminal.

Classify failures by next action:

- Hard invariant violation: stop or fail fast. Example: illegal artifact path, missing non-recoverable artifact, invalid schema that cannot be interpreted.
- Baseline problem: enter human checkpoint before changing source/intent/contract/brief/research.
- Repairable plan/content problem: route back to the responsible agent with current artifact, validation failed_items, contract, and carryover context.
- Repeated repairable failure: stop automatic looping and enter a human checkpoint; on `continue`, release exactly one retry budget and route back to repair.

Rule of thumb:

- Retry limit means "ask the human before another automatic loop".
- Retry limit does not mean "dead end" when the failure is locally repairable.

## Deterministic System Constraints

Do not ask the model to be the source of truth for constraints that the system can compute.

Prefer deterministic generation for:

- Fix contracts derived from previous review/fact-check failed_items.
- Allowed artifact paths for an agent/stage/round.
- Current round file names and validation targets.
- Retry budgets and checkpoint policies.

The model may explain, map, draft, or revise content, but the system should own IDs, paths, allowed writes, and recovery budgets.

## Evaluator Context Rule

Evaluator agents should not rely on old session memory.

For validators, reviewers, and fact-checkers:

- Create or use isolated context when prior session history can pollute the current round.
- Inject the exact current artifact being evaluated.
- Inject the effective contract and any fix contract.
- State the only allowed output artifact path.
- Treat direct `user_input` as additional context, not as a replacement for workflow-built run input.

This prevents round-N evaluators from accidentally validating round N-1 artifacts because old session history or raw user input dominated the prompt.

## Human Interaction Semantics

Do not overload one field or button with multiple meanings.

Separate these concepts:

- Approval note: audit-only text attached to a permission decision.
- Message to agent: user input injected into model context.
- Workflow decision: continue, rewrite, retry, block, or finalize.
- Tool approval: permission to execute a specific pending operation.

Recommended approval UI actions:

- `Ask Agent`: talk to the model while approval remains pending.
- `Approve Once`: approve this operation once.
- `Approve Always`: approve matching future operations in scope.
- `Deny`: reject the pending operation.

If `Ask Agent` can change a pending operation, require a structured function call such as `update_pending_tool_call` and show the diff before approval.

## Structured Output Rule

Any model output that changes behavior must be structured.

Use function calls, JSON schema, or typed artifacts for:

- Updating pending tool arguments.
- Marking intent as ready or needing clarification.
- Returning review verdicts.
- Returning fact-check risk.
- Declaring source sufficiency.
- Choosing retry, rewrite, or finalize.

Do not rely on:

- Heading names.
- Natural-language phrases like "looks good".
- Regex over broad model prose unless used only as a compatibility fallback.

## Test-First Regression Rule

When fixing a user-visible regression, write or update the behavior test before claiming the fix is complete.

Preferred test shape:

- Start from the public service/UI action, not a private helper.
- Assert persisted state, emitted event, and final side effect.
- Include the old failing condition as a fixture or scenario.
- Keep mocks only at external boundaries such as model APIs, search APIs, or network calls.
- For live-provider tests, keep them separate from normal CI and name required environment variables.

If a pre-existing test would have caught the bug but did not fail, strengthen that test instead of adding a duplicate.

## Failure Classification

Classify failures in a way that determines next action.

Examples:

- `network_error`: retry or switch backend.
- `parse_error`: inspect adapter/schema.
- `encrypted_payload`: reject as unusable source.
- `no_results`: alter query or ask user for sources.
- `insufficient_sources`: block research/planning until source threshold is met.
- `missing_artifact`: rerun responsible stage or fail fast.
- `approval_denied`: stop or request alternative.
- `timeout`: resume, retry, or show background status.

The UI should show both the failure class and the next available action.

## Observability Requirements

A user-visible flow should be reconstructable from durable events.

For long-running or approval flows, emit events like:

- `*.started`
- `*.blocked`
- `*.resolved`
- `*.resume.started`
- `*.resume.completed`
- `*.failed`

Event payloads should include:

- Workflow ID.
- Run ID.
- Session ID.
- Approval ID or tool call ID.
- Previous state and next state when relevant.
- Failure class and reason.
- Artifact path when a file is involved.

## Completion Gate

Do not call agentic workflow work complete until the verification chain matches the user-visible claim.

Minimum gate:

- State transition is encoded in the state machine or typed service boundary.
- Structured model output or artifact schema is validated.
- Regression test covers the public path.
- Event/log/artifact evidence proves the path happened.
- UI reads the same source of truth as the runtime.

For UI-impacting changes, verify the running app when feasible. A passing unit test is not enough if the reported issue was "clicking did nothing", "status did not change", or "the UI showed stale content".

## Testing Rule

Every repeated bug or user-visible regression should add an integration test that follows the real chain.

Prefer tests like:

- `Ask Agent -> update pending tool call -> Approve Once -> updated content is written`.
- `Review FAIL -> auto rewrite next round -> review PASS -> fact-check`.
- `Fact-check high risk -> auto rewrite until max rounds -> block at max`.
- `Search encrypted payload -> result_count=0 -> research blocks with insufficient_sources`.
- `Approve fs_write -> resume events emitted -> workflow stage advances`.

Avoid only testing helper functions when the bug happened in the cross-module flow.

## UI Debugging Pattern

For "I clicked and nothing happened" issues, inspect in this order:

1. Did the button action call the expected service method.
2. Did the service persist a changed state.
3. Did the event log record the transition.
4. Did the background worker continue or fail.
5. Did the UI read the correct state source.
6. Is there loading/progress feedback while the operation is running.
7. Is stale cache/session state hiding the updated state.

## Design Review Questions

Ask these before approving a design:

- What is the single source of truth for this transition.
- Which structured field decides whether to continue, retry, block, or finalize.
- What does the user see while the model/API call is running.
- Can the user distinguish approval, message-to-agent, and workflow decision.
- What failure classes exist and what action does each trigger.
- What event sequence proves the flow happened.
- Which integration test would fail if this bug returned.

## Output Style

When using this skill, produce concise engineering output:

- State the risk or design issue first.
- Name the exact boundary that should own the state.
- Prefer structured protocols over prompt wording.
- Recommend one or two integration tests that pin the behavior.
- Avoid broad rewrites unless the current boundary cannot support the required behavior.
