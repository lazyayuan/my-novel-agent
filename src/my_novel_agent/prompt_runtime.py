#!/usr/bin/env python3
"""Prompt runtime for Markdown-managed system prompts."""

from __future__ import annotations

import datetime
import re
import shutil
import sys
from pathlib import Path
from typing import Callable

import yaml

from my_novel_agent.permissions import PermissionsConfig, describe_permissions


DYNAMIC_BOUNDARY = "=== DYNAMIC_BOUNDARY ==="

_PLACEHOLDER_PATTERN = re.compile(r"\{\{([a-zA-Z_][a-zA-Z0-9_]*)\}\}")
_SUPPORTED_DYNAMIC_SECTIONS = {"tools", "skills", "runtime_context", "permissions"}
_SUPPORTED_PLACEHOLDERS = {
    "workdir",
    "model",
    "agent_name",
    "agent_role",
    "team_name",
    "current_date",
    "novel_context",
    "platform",
    "graph_project_id",
}


class PromptRuntimeError(RuntimeError):
    """Raised when prompt assembly fails."""


class PromptRuntime:
    """Load and assemble prompts from Markdown files on each build call."""

    def __init__(
        self,
        workdir: Path,
        tools_provider: Callable[..., list],
        skills_provider: Callable[[], list],
        model: str = "",
        model_provider: Callable[[], str] | None = None,
        prompts_dir: Path | None = None,
        permissions_config: PermissionsConfig | None = None,
        package_dir: Path | None = None,
    ):
        self.workdir = Path(workdir)
        if model_provider is not None and not callable(model_provider):
            raise PromptRuntimeError("model_provider must be callable")
        if model_provider is None:
            fixed_model = str(model or "")
            self._model_provider = lambda: fixed_model
        else:
            self._model_provider = model_provider
        self.model = str(model or "")
        if prompts_dir:
            self.prompts_dir = Path(prompts_dir)
        else:
            workdir_prompts = self.workdir / "prompts"
            if workdir_prompts.exists():
                self.prompts_dir = workdir_prompts
            elif package_dir:
                self.prompts_dir = Path(package_dir) / "prompts"
            else:
                self.prompts_dir = workdir_prompts
        self._tools_provider = tools_provider
        self._skills_provider = skills_provider
        self._permissions_config = permissions_config

    def build(
        self,
        prompt_name: str,
        agent_name: str = "",
        agent_role: str = "",
        team_name: str = "",
        runtime_context: dict | None = None,
    ) -> str:
        meta, body = self._load_agent(prompt_name)
        sections = meta.get("sections", [])
        dynamic_sections = meta.get("dynamic", [])

        unknown_dynamic = [name for name in dynamic_sections if name not in _SUPPORTED_DYNAMIC_SECTIONS]
        if unknown_dynamic:
            raise PromptRuntimeError(
                f"Unknown dynamic section(s) in '{prompt_name}': {', '.join(sorted(unknown_dynamic))}"
            )

        context = {
            "workdir": str(self.workdir),
            "model": str(self._model_provider() or ""),
            "agent_name": str(agent_name or meta.get("name") or prompt_name),
            "agent_role": str(agent_role),
            "team_name": str(team_name),
            "current_date": datetime.date.today().isoformat(),
            "platform": "Windows" if sys.platform == "win32" else sys.platform,
        }
        if isinstance(runtime_context, dict):
            for key, value in runtime_context.items():
                context[str(key)] = value

        parts = []
        rendered_body = self._render_placeholders(body, context).strip()
        if rendered_body:
            parts.append(rendered_body)

        for section_name in sections:
            section_text = self._load_section(section_name)
            rendered = self._render_placeholders(section_text, context)
            if rendered.strip():
                parts.append(rendered.strip())

        parts.append(DYNAMIC_BOUNDARY)
        for dynamic_name in dynamic_sections:
            dynamic_text = self._build_dynamic_section(dynamic_name, context)
            if dynamic_text.strip():
                parts.append(dynamic_text.strip())

        return "\n\n".join(parts)

    def _load_agent(self, agent_name: str) -> tuple[dict, str]:
        filename = agent_name if agent_name.endswith(".md") else f"{agent_name}.md"
        path = self.prompts_dir / "agents" / filename
        if not path.exists():
            raise PromptRuntimeError(f"Missing agent prompt file: {path}")
        return self._parse_prompt_file(path.read_text(encoding="utf-8"), path)

    def _load_section(self, section_name: str) -> str:
        # Novel user sections are editable artifacts in workdir/novel/; if
        # missing, seed them from the package template (prompts/novel/) so the
        # entry point is visible to the user.
        workdir_path = self.workdir / "novel" / f"{section_name}.md"
        if workdir_path.exists():
            return workdir_path.read_text(encoding="utf-8")
        template_path = self.prompts_dir / "novel" / f"{section_name}.md"
        if template_path.exists():
            workdir_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(template_path, workdir_path)
            return template_path.read_text(encoding="utf-8")
        path = self.prompts_dir / "sections" / f"{section_name}.md"
        if not path.exists():
            raise PromptRuntimeError(f"Missing section prompt file: {path}")
        return path.read_text(encoding="utf-8")

    def _parse_prompt_file(self, text: str, path: Path) -> tuple[dict, str]:
        normalized = text.replace("\r\n", "\n")
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", normalized, re.DOTALL)
        if not match:
            raise PromptRuntimeError(f"Agent prompt must start with YAML front matter: {path}")

        front_matter = match.group(1)
        body = match.group(2)
        try:
            meta = yaml.safe_load(front_matter) or {}
        except yaml.YAMLError as exc:
            raise PromptRuntimeError(f"Invalid YAML front matter in {path}: {exc}") from exc

        if not isinstance(meta, dict):
            raise PromptRuntimeError(f"Front matter must be a mapping in {path}")

        sections = meta.get("sections", [])
        dynamic = meta.get("dynamic", [])
        if not isinstance(sections, list) or not all(isinstance(item, str) for item in sections):
            raise PromptRuntimeError(f"'sections' must be a list of strings in {path}")
        if not isinstance(dynamic, list) or not all(isinstance(item, str) for item in dynamic):
            raise PromptRuntimeError(f"'dynamic' must be a list of strings in {path}")
        return meta, body

    def _render_placeholders(self, text: str, context: dict) -> str:
        found = {match.group(1) for match in _PLACEHOLDER_PATTERN.finditer(text)}
        unknown = sorted(found - _SUPPORTED_PLACEHOLDERS)
        if unknown:
            raise PromptRuntimeError(f"Unknown placeholder(s): {', '.join(unknown)}")

        def replacer(match: re.Match) -> str:
            key = match.group(1)
            return str(context.get(key, ""))

        return _PLACEHOLDER_PATTERN.sub(replacer, text)

    def _build_dynamic_section(self, name: str, context: dict) -> str:
        if name == "tools":
            return self._render_tools(context)
        if name == "skills":
            return self._render_skills()
        if name == "runtime_context":
            return self._render_runtime_context(context)
        if name == "permissions":
            return self._render_permissions(context)
        raise PromptRuntimeError(f"Unknown dynamic section: {name}")

    def _render_permissions(self, context: dict) -> str:
        if self._permissions_config is None:
            return ""
        # Coupling note: the `agent_name` in context must match a role key in
        # permissions.json (e.g. "lead_agent", "writer_agent").  The value is
        # passed directly to describe_permissions() as the role, so a mismatch
        # silently produces an empty permissions list.
        role = str(context.get("agent_name", "") or "")
        return describe_permissions(self._permissions_config, role)

    def _render_tools(self, context: dict | None = None) -> str:
        try:
            tools = self._tools_provider(context or {}) or []
        except TypeError:
            tools = self._tools_provider() or []
        lines = ["# Available tools"]
        if not tools:
            lines.append("- (none)")
            return "\n".join(lines)

        for tool in tools:
            name = str(tool.get("name", "unknown"))
            desc = str(tool.get("description", "")).strip()
            schema = tool.get("input_schema", {})
            props = schema.get("properties", {}) if isinstance(schema, dict) else {}
            params = ", ".join(str(param) for param in props.keys())
            signature = f"{name}({params})" if params else f"{name}()"
            lines.append(f"- {signature}: {desc}")
        return "\n".join(lines)

    def _render_skills(self) -> str:
        skills = self._skills_provider() or []
        lines = ["# Available skills"]
        if not skills:
            lines.append("- (none)")
            return "\n".join(lines)

        for skill in skills:
            name = str(skill.get("name", "unknown"))
            desc = str(skill.get("description", "-"))
            lines.append(f"- {name}: {desc}")
        return "\n".join(lines)

    def _render_runtime_context(self, context: dict) -> str:
        lines = [
            "# Dynamic context",
            f"Current date: {context.get('current_date', '')}",
            f"Working directory: {context.get('workdir', '')}",
            f"Model: {context.get('model', '')}",
            f"Agent: {context.get('agent_name', '')}",
            f"Role: {context.get('agent_role', '')}",
        ]
        team_name = str(context.get("team_name", "")).strip()
        if team_name:
            lines.append(f"Team: {team_name}")
        return "\n".join(lines)
