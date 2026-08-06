import re
from pathlib import Path


class SkillLoader:
    def __init__(self, skills_dir: Path):
        self.skills = {}
        if skills_dir.exists():
            for f in sorted(skills_dir.rglob("SKILL.md")):
                text = f.read_text(encoding="utf-8")
                match = re.match(r"^---\n(.*?)\n---\n(.*)", text, re.DOTALL)
                meta, body = {}, text
                if match:
                    for line in match.group(1).strip().splitlines():
                        if ":" in line:
                            k, v = line.split(":", 1)
                            meta[k.strip()] = v.strip()
                    body = match.group(2).strip()
                name = meta.get("name", f.parent.name)
                # agent_callable 默认 true
                if "agent_callable" not in meta:
                    meta["agent_callable"] = "true"
                self.skills[name] = {"meta": meta, "body": body}

    def descriptions(self) -> str:
        if not self.skills: return "(no skills)"
        return "\n".join(f"  - {n}: {s['meta'].get('description', '-')}" for n, s in self.skills.items())

    def metadata(self) -> list:
        """返回 agent_callable=true 的 skill列表，用于 load_skill 工具。"""
        return [
            {"name": name, "description": skill["meta"].get("description", "-")}
            for name, skill in self.skills.items()
            if skill["meta"].get("agent_callable", "true").lower() == "true"
        ]

    def get_agent_target(self, name: str) -> str:
        """获取 skill的目标 agent，未指定返回 None。"""
        s = self.skills.get(name)
        if not s: return None
        return s["meta"].get("agent") or None

    def load(self, name: str) -> str:
        s = self.skills.get(name)
        if not s: return f"Error: Unknown skill '{name}'. Available: {', '.join(self.skills.keys())}"
        return f"<skill name=\"{name}\">\n{s['body']}\n</skill>"