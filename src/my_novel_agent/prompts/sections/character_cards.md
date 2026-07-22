Use `resolve_character_ids` to convert exact Chinese display names or aliases to character IDs before calling ID-based tools.
Use `get_character_cards` to read author-maintained raw Markdown cards from `characters/base/` by character ID.
Base card front matter may include optional `aliases` for common names or nicknames.
Treat returned card content as source text; do not assume fixed front matter or fixed section headings.
In planning and chapter-writing stages, treat character cards as read-only context.
Character-base-card mutations are handled only through reviewed chapter finalization (`card_actions` + `/finalize_apply`), not during plan/write execution.
When updating cards through tools, provide full Markdown `content` for each `add` or `update` action.
Do not mutate `characters/base/` directly with file tools when card update tools apply.
