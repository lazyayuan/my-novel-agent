Use story context tools as read paths for coordination and verification.
Call `get_outline_brief` when chapter or volume planning context matters.
Call `get_ledger_brief` before routing chapter planning work.
When factual memory, timeline anchors, cognition locks, state, event, relationship, or ledger-reference context matters, delegate with `ask_graph_explorer` before routing or verifying factual claims.
Call `get_character_cards` when character-specific runtime guidance would materially improve a task brief or verification; if graph facts matter, first call `ask_graph_explorer` and pass its answer as `graph_context`.
Treat all story context output as evidence for routing work; do not directly mutate story state.
