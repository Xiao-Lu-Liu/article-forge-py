# Test Intent Change Request Process

When a frozen test intent in `docs/testing/*.yaml` must be modified, a **change request** is required.

## Why Change Requests?

Test intents are frozen after implementation starts to ensure that tests remain independent of the implementation. If an implementer could freely modify test intents, the "blind case writer" protection would be undermined.

## When Is a Change Request Required?

A change request is required when:

- You modify `docs/testing/*.yaml` AND also modify `app/**/*.py` in the same session
- Gate 3 (`check_implementer_did_not_modify_frozen_test_intent.py`) will flag this

## How to Create a Change Request

1. Create a file at: `docs/testing/change-requests/<task_id>-<timestamp>.md`

   Example: `docs/testing/change-requests/TASK-M3-REVIEW-RETRY-20260511-143000.md`

2. The file must include:

```markdown
---
task_id: TASK-M3-REVIEW-RETRY
original_intent: |
  Original test intent description here
reason: |
  Why is this change necessary?
  Is it a design change or an implementation mismatch?
is_design_change: true/false
affected_tests:
  - M3-T002
---
```

## Fields

| Field | Required | Description |
|-------|----------|-------------|
| `task_id` | Yes | The task ID this change request applies to |
| `original_intent` | Yes | What the original test intent said |
| `reason` | Yes | Why the change is necessary |
| `is_design_change` | Yes | `true` if design doc needs updating; `false` if implementation doesn't match |
| `affected_tests` | Yes | List of test IDs that need adjustment |

## Change Request Approval

Change requests should be reviewed by the **Acceptance Validator** or **Design Author** before being merged. The implementer should not self-approve their own change requests.

## Related Gates

- **Gate 3**: `check_implementer_did_not_modify_frozen_test_intent.py` — enforces change request requirement
- **Gate 4**: `check_acceptance_test_edits_require_justification.py` — requires justification for acceptance test edits
