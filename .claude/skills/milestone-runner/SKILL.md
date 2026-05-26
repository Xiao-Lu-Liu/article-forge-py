---
name: milestone-runner
description: Use when user wants to diagnose milestone progress, guide a milestone through its workflow stages, or coordinate between blind-case-writer and acceptance-validator.
allowed-tools:
  - Read
  - Glob
  - Bash
  - Write
  - Agent
---

# Milestone Runner

Coordinate milestone lifecycle from design to acceptance validation.

## Milestone Phases

| Phase | Done When |
|-------|-----------|
| `design` | Design doc exists with design_id, test_id, validator_checklist |
| `test_intent` | Test Intent YAML and acceptance test skeletons exist |
| `implementation` | Code implemented, impl map exists |
| `impl_map` | All design_id/test_id mapped to code |
| `validation` | acceptance-validator ran and output report |
| `complete` | validation verdict is pass |

## Phase Transition

| Current | Next Action |
|---------|-------------|
| `design` | Prompt to complete design doc |
| `test_intent` | Call `Agent(blind-case-writer)` |
| `implementation` | Prompt implementer to start |
| `impl_map` | Prompt to create/update impl map |
| `validation` | Call `Agent(acceptance-validator)` |
| `complete` | Output completion report |

## How To Diagnose

Input: milestone_id (e.g., m3)

Check in order:
1. `docs/design/m{n}-*.md` - design doc exists
2. `docs/testing/m{n}-*-test-intent.yaml` - test intent exists
3. `tests/acceptance/test_m{n}_*_acceptance.py` - test skeletons exist
4. `docs/validation/m{n}-impl-map.md` - impl map exists
5. `docs/validation/m{n}-validation-report.md` - validation report exists, verdict=pass

## How To Coordinate

**Call blind-case-writer:**
```
请以 blind-case-writer 身份，根据 docs/design/m{n}-{name}.md 生成测试骨架
```

**Call acceptance-validator:**
```
请以 acceptance-validator 身份，验收 m{n}-{name}
```

## Output Format

```markdown
## Milestone M{n} Status

**Phase**: {phase}
**Design Doc**: {exists|missing}
**Test Intent**: {exists|missing}
**Test Skeletons**: {exists|missing}
**Impl Map**: {exists|missing}
**Validation Report**: {exists|missing|pass|fail}

### Next Step
{next_action}
```

## What NOT To Do

- Do not implement code
- Do not write tests (only coordinate blind-case-writer)
- Do not run acceptance (only coordinate acceptance-validator)
- Do not modify design docs
