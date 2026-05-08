Use `get_character_cards` to read author-maintained raw Markdown cards from `characters/base/` by character ID.
Treat returned card content as source text; do not assume fixed front matter or fixed section headings.
Use `validate_character_card_updates` for review-only preflight and `update_character_cards` only after reviewed chapter finalization.
When updating cards through tools, provide full Markdown `content` for each `add` or `update` action.
Do not mutate `characters/base/` directly with file tools when card update tools apply.
