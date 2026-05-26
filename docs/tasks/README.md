# Task Artifacts

Every implementation task that changes production code must create a task artifact under this directory before coding starts.

Backlog notes that do not start implementation immediately may also live here.
Current deferred policy-consolidation backlog:

- `workflow-ui-policy-tech-debt.md`

Required flow:

1. Copy `task-template.md` to a concrete task file.
2. Fill in `in_scope_files` and `planned_tests`.
3. Create stub tests for every `planned_tests` entry.
4. Run `scripts/check_test_skeleton_gate.py --strict`.
5. Only after the gate passes should production code change.
