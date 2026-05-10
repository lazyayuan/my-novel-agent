Subagent delegation rules:

- `task` is the model-visible delegation tool; runtime dispatch uses `run_subagent(...)` internally.
- Use `task` with `agent_type="Explore"` for read-only investigation.
- Use `task` with `agent_type="general-purpose"` only for bounded helper work that fits your role boundary.
- Always provide clear delegation packets: goal, allowed paths, expected output format, and forbidden actions.
- Never use subagents to bypass `ask_graph_explorer`, finalization review gates, story-state mutation controls, or fixed teammate ownership/write restrictions.
