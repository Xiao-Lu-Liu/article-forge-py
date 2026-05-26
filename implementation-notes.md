# Implementation Notes

Notes on how the current Article Forge Python implementation interprets, narrows, or diverges from the runtime-first specification in `SPEC.md`, `PLAN.md`, and the milestone design docs.

- Project: `article-forge-py`
- Scope: local single-user MVP
- Updated: 2026-05-25

## Summary

The implementation follows the spec's main architectural direction: a reusable local Agent Runtime first, with Article Workflow implemented as the first built-in workflow. The codebase also keeps the spec's recovery and auditability bias by separating runtime evidence from article artifacts.

The biggest interpretation is product shape: the implementation prioritizes a workflow-centered Streamlit workbench over a broad set of standalone pages. The biggest deliberate narrowing is scope: provider setup, approvals, workflow stepping, artifact inspection, and checkpoint handling are implemented for local MVP use, not for multi-user, distributed, browser-automation, or IDE-integrated operation.

## Design Decisions

### Runtime and workflow stay separate

Runtime primitives live under `app/runtime/`, workflow-specific policy under `app/workflows/article/`, persistence helpers under `app/storage/`, and UI/CLI access through `app/service/`. This keeps Article Workflow from becoming the implicit runtime kernel.

### Services are the public application boundary

`WorkflowService` and `RuntimeService` are treated as the shared boundary for CLI and Streamlit. UI pages should not reach directly into stores or orchestrator internals unless they are only rendering already-exposed service data.

### Structured state beats text heuristics

Intent clarification uses structured fields such as `intent_status`, `can_proceed`, `questions`, and `recommended_option_id`. Text parsing remains a compatibility fallback, not the primary state machine signal.

### Workflow Detail is the main control room

The UI direction is to make one workflow detail page explain the next action, current state, artifacts, checkpoints, and related run evidence. Run Detail remains available for advanced diagnosis rather than being the normal user path.

### Provider misconfiguration must be visible

The workflow should not report fake success when no LLM provider is configured. The runtime preserves skeleton compatibility for low-level tests, but workflow stepping is expected to expose provider errors to the user and to persisted state.

### Destructive cleanup follows the whole evidence chain

Deleting a workflow is interpreted as deleting the related article artifacts plus runtime evidence tied to the workflow's runs and sessions, including approvals and event logs. This is broader than deleting only a visible workflow row.

## Deviations

| Spec or plan expectation | Current interpretation | Why |
| --- | --- | --- |
| Initial plan listed standalone runtime modules and broad page set. | Runtime modules exist, but application behavior is intentionally mediated by service classes and a workflow-first UI. | This keeps CLI and UI behavior consistent and makes the app easier to operate as a writing workbench. |
| Approval Center was originally a top-level UI surface. | Approval behavior is still a runtime capability, but the normal user path is folded into workflow operations where possible. | The user-facing product was easier to understand when approvals were treated as one workflow task, not as a separate destination. |
| The old article workflow assets could have been rewritten into a new Python-native prompt system. | The implementation keeps the old article production contracts and prompt assets as source material, then wraps them with Python workflow contracts. | Preserving known-good writing behavior was safer than redesigning the writing protocol while also building the runtime. |
| Slug policy could have been ASCII-only for simple filesystem safety. | Slugs are validated but allow Chinese characters where safe. | The product is used for Chinese article workflows; ASCII-only naming would make normal use awkward. |
| Run Detail could list all historical runs. | Run Detail is filtered toward runs linked to existing workflows. | Showing stale or orphan runtime records made the UI look inconsistent with the current workbench state. |

## Tradeoffs

### Streamlit first, custom frontend later

Streamlit limits interaction polish and layout control, but it kept the MVP local, inspectable, and quick to iterate. A custom web frontend would improve long-term UX but would add API, state sync, and build-system cost before the runtime behavior is fully stable.

### Persist JSON files instead of adding a database

Files keep runtime evidence transparent and easy to debug. A database would simplify querying at scale, but the current single-user local MVP benefits more from direct inspectability and simple recovery.

### Compatibility fallbacks remain in place

Some APIs accept older shapes, such as slug-only workflow creation or legacy intent text formats. This adds branch logic, but it protects existing tests and transition paths while the workflow protocol evolves.

### Approval and clarification are deliberately separate

Tool approval answers whether the agent may perform an operation. Intent clarification answers what the article should be. Keeping these separate avoids turning runtime permission prompts into business workflow questions.

## Open Questions

### Should Approval Center stay removed from normal navigation?

The current direction favors Workflow Detail as the main operating surface. Confirm whether a standalone approval page should stay hidden/removed or return as an advanced diagnostics page.

### What is the final boundary for series navigation?

The writing workflow has series fields and previous-article context, but the publication/navigation update path still needs a confirmed source of truth for final reading order.

### How strict should artifact contracts become?

The workflow currently balances markdown compatibility with structured state. Confirm whether future stages should require machine-readable blocks for every artifact, not just intent and validation-sensitive steps.

### When should the runtime storage move beyond local files?

Local files fit the MVP. If concurrent runs, multi-user access, or cross-machine history become goals, the storage contract should be revisited before adding more features on top.

## What To Check When Revising

- Public behavior changes should update `SPEC.md`, `PLAN.md`, design docs, tests, and validation docs together when applicable.
- New milestone docs should include `Tests that pin behavior` and a validator checklist.
- Runtime evidence should remain inspectable under runtime sessions, runs, events, approvals, and workspaces.
- UI changes should be verified in the running Streamlit app, because stale server processes can make browser checks misleading.

This document is descriptive. It does not change runtime behavior or serve as an acceptance report.
