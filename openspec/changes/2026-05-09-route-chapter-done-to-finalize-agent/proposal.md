# OpenSpec Propose: Route Chapter Done To Finalize Agent

## Why

Manual `/chapter_done` still used a short-lived `chapter_finalizer` prompt to synchronously extract finalization JSON, while the fixed three-agent pipeline already has `finalize_agent` and scoped finalization draft tools.

Keeping both paths duplicates finalization behavior and prompt guidance. The manual command should become a routing command: validate the completed chapter reference, create a persistent task owned by `finalize_agent`, and let the existing teammate path generate review drafts.

## What Changes

- Change `/chapter_done CH-### chapters/chapter_N.md` to create an owner-scoped task for `finalize_agent`.
- Validate the chapter id/path before creating the task, but do not write finalization JSON in the command itself.
- Remove the short-lived `chapter_finalizer` prompt and host-side model call.
- Remove the broad `draft_chapter_finalization` tool from the global tool schema and handler table.
- Keep `/finalize_apply`, `/finalize_retry_graph`, `/finalize_skip`, and the domain draft write tools unchanged.

## Non-Goals

- Do not let `finalize_agent` apply ledger, character-card, or graph mutations.
- Do not change the reviewed apply order.
- Do not remove `ChapterFinalizationManager.draft_chapter` unit coverage in this change.

## Impact

- Affected code: `s_full.py`, `chapter_finalization.py`, prompt files, tests, and AGENTS.md.
- Affected capabilities: `chapter-finalization`, `agent-runtime`.
