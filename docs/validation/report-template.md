---
milestone: M1
verdict: fail
blockers:
  - replace with a real blocker when verdict is fail
unmet_acceptance_criteria:
  - criterion not yet met
spec_deviations:
  - deviation from SPEC.md
acceptance_gaps:
  - missing test or weak acceptance criterion
reference_mismatches:
  - mismatch against the referenced Claude Code mechanism
next_actions:
  - concrete next action
---

# Validation Report

Use YAML frontmatter as the machine-readable schema.

- `verdict: pass` requires `blockers: []`
- `verdict: fail` requires at least one blocker
- Every list field should remain present, even when empty

Body sections below the frontmatter are optional and may contain the human-readable analysis.
