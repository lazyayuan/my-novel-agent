Allowed file sources:
- `planning/outlines/global.md`: global story outline.
- `planning/outlines/volumes/<VOL-ID>.md`: volume outline, with IDs like `VOL-001`.
- `planning/outlines/chapters/<CH-ID>.md`: canonical chapter outline, with IDs like `CH-002`.
- `characters/base/<character_id>.md`: author-maintained base character cards.
- `ledgers/desire/<state>/<DES-ID>.md`: desire ledger entries.
- `ledgers/cost/<state>/<COST-ID>.md`: cost ledger entries.
- `ledgers/info_gap/<state>/<INFO-ID>.md`: information-gap ledger entries.
- `chapters/<chapter_file>.md`: chapter draft or final text.
- `planning/finalizations/<CH-ID>/finalization.json`: reviewed chapter finalization metadata.
- `planning/finalizations/<CH-ID>/ledger_actions.json`: reviewed ledger finalization draft.
- `planning/finalizations/<CH-ID>/card_actions.json`: reviewed character-card finalization draft.
- `planning/finalizations/<CH-ID>/graph_actions.json`: reviewed graph finalization draft.

Examples:
- Read the global outline with `read_file` path `planning/outlines/global.md`.
- Read a volume outline with `read_file` path `planning/outlines/volumes/VOL-001.md`.
- Read a canonical chapter outline with `read_file` path `planning/outlines/chapters/CH-002.md`.
- Read a base character card with `read_file` path `characters/base/char_lin_muchen.md`.
- Read an active desire ledger with `read_file` path `ledgers/desire/active/DES-001.md`.
- Read a locked cost ledger with `read_file` path `ledgers/cost/locked/COST-002.md`.
- Read an archived information-gap ledger with `read_file` path `ledgers/info_gap/archived/INFO-003.md`.
- Write a chapter draft with `write_file` path `chapters/chapter_2.md`.
- Read finalization metadata with `read_file` path `planning/finalizations/CH-002/finalization.json`.
- Read a graph finalization draft with `read_file` path `planning/finalizations/CH-002/graph_actions.json`.
