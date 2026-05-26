---
task_id: TECH-DEBT-WORKFLOW-UI-POLICY
title: Workflow Service/UI Policy Consolidation Backlog
status: backlog
created_at: 2026-05-21
owner: unassigned
priority: P1/P2
---

# Workflow Service/UI Policy Consolidation Backlog

## Background

`checkpoint_policy.py` now centralizes checkpoint reasons, labels, allowed resolutions, and resolution side effects. This fixed a real drift bug where `orchestrator` understood `plan_validation_retry_required`, but the UI-facing `WorkflowService.resolve_checkpoint()` did not.

The same drift pattern may still exist in adjacent workflow UI/service surfaces. These items are intentionally deferred and should be handled in a later refactor rather than mixed into the current checkpoint fix.

## P1: Workflow Status Policy

### Risk

Workflow status meaning is still partly duplicated between service behavior and UI presentation.

Known scattered areas:

- `app/ui/pages/workflow_detail.py`: `STATUS_HELP`
- `app/ui/pages/dashboard.py`: running/waiting/completed counters
- `app/service/workflow_service.py`: status-based stepping guards and next-action descriptions
- `app/service/workflow_step_executor.py`: status-based auto-continue and stale-step recovery guards

### Failure Mode

Adding or changing a `WorkflowStatus` can make service behavior valid while UI text, dashboard counters, or control availability stay stale.

### Proposed Fix

Create a `workflow_status_policy.py` or equivalent shared registry that defines:

- user-facing label/help text
- dashboard bucket/category
- whether a workflow can be stepped
- whether it is terminal
- whether it requires user action

### Tests That Should Pin Behavior

- Every `WorkflowStatus` has a registered policy.
- Dashboard bucket coverage includes every status.
- Step-button availability uses the policy rather than local status lists.
- Stale recovery guards match the policy.

## P1: Workflow Next Action Policy

### Risk

`WorkflowService.get_next_action()` still mixes business next-action calculation with UI-facing description strings.

Known scattered areas:

- `app/service/workflow_service.py`: `WorkflowNextAction`, `action_map`, status-to-action branches
- `app/ui/pages/workflow_detail.py`: rendering and button behavior keyed by `next_action.action_type`
- `app/workflows/article/spec.py`: `STAGE_TO_ACTOR`

### Failure Mode

Adding a new stage or agent can produce a valid backend next action while the UI displays a generic or wrong action label.

### Proposed Fix

Create a `workflow_action_policy.py` or extend the existing article spec layer so that it defines:

- action type label
- primary button label
- whether the action requires article input
- whether the action is user-blocking
- default agent/stage description

### Tests That Should Pin Behavior

- Every `WorkflowNextAction.action_type` has UI policy coverage.
- Every actor in `STAGE_TO_ACTOR` has a display label.
- UI rendering reads labels/options from policy, not local maps.

## P2: Runtime Approval Policy

### Risk

Runtime approval behavior is mostly stable, but approval action labels and UI buttons are still hardcoded in `payload_view.py`.

Known scattered areas:

- `app/runtime/models.py`: `ApprovalStatus`
- `app/runtime/approval_service.py`: approval semantics
- `app/ui/payload_view.py`: `Approve Once`, `Deny`, `Approve Always` buttons and status rendering

### Failure Mode

If approval statuses or approval scopes grow, the runtime may support a new status/scope while the UI lacks the right label, action, or safety copy.

### Proposed Fix

Create an `approval_policy.py` only when approval semantics expand. Keep this P2 until there is a concrete new approval status/scope.

The policy should define:

- status labels
- allowed UI actions for pending approval
- per-scope safety copy
- default button labels

### Tests That Should Pin Behavior

- Every `ApprovalStatus` has display coverage.
- Every approval scope with special safety copy is registered.
- UI approval panel renders actions from policy.

## Current Non-Goal

Do not rewrite the full workflow state machine as part of these backlog items. The near-term goal is to remove duplicated service/UI policy maps while preserving current behavior.
