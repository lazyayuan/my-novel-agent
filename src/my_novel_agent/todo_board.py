class TodoManager:
    def __init__(self):
        self._items: dict[str, list] = {}  # agent_name -> items

    def update(self, items: list, agent_name: str = "unknown") -> str:
        validated, ip = [], 0
        for i, item in enumerate(items):
            content = str(item.get("content", "")).strip()
            status = str(item.get("status", "pending")).lower()
            af = str(item.get("activeForm", "")).strip()
            if not content: raise ValueError(f"Item {i}: content required")
            if status not in ("pending", "in_progress", "completed"):
                raise ValueError(f"Item {i}: invalid status '{status}'")
            if not af: raise ValueError(f"Item {i}: activeForm required")
            if status == "in_progress": ip += 1
            validated.append({"content": content, "status": status, "activeForm": af})
        if len(validated) > 20: raise ValueError("Max 20 todos")
        if ip > 1: raise ValueError("Only one in_progress allowed")
        self._items[agent_name] = validated
        return self.render(agent_name)

    def render(self, agent_name: str = "unknown") -> str:
        items = self._items.get(agent_name, [])
        if not items: return "No todos."
        lines = []
        for item in items:
            m = {"completed": "[x]", "in_progress": "[>]", "pending": "[ ]"}.get(item["status"], "[?]")
            suffix = f" <- {item['activeForm']}" if item["status"] == "in_progress" else ""
            lines.append(f"{m} {item['content']}{suffix}")
        done = sum(1 for t in items if t["status"] == "completed")
        lines.append(f"\n({done}/{len(items)} completed)")
        return "\n".join(lines)

    def has_open_items(self, agent_name: str = "unknown") -> bool:
        items = self._items.get(agent_name, [])
        return any(item.get("status") != "completed" for item in items)