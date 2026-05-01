#!/usr/bin/env python3
"""Lead-loop hook runtime."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


HOOK_EVENTS = ("SessionStart", "PreToolUse", "PostToolUse")


class HookManager:
    """Load and execute local shell hooks with trust gating."""

    def __init__(
        self,
        workdir: Path,
        config_name: str = ".hooks.json",
        trust_marker_name: str = ".hooks.trusted",
        timeout_seconds: int = 30,
    ):
        self.workdir = Path(workdir)
        self.config_path = self.workdir / config_name
        self.trust_marker = self.workdir / trust_marker_name
        self.timeout_seconds = int(timeout_seconds)
        self.hooks = {event: [] for event in HOOK_EVENTS}
        self._load_config()

    def _load_config(self):
        if not self.config_path.exists():
            return
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return

        hooks = data.get("hooks", {}) if isinstance(data, dict) else {}
        if not isinstance(hooks, dict):
            return
        for event in HOOK_EVENTS:
            event_hooks = hooks.get(event, [])
            if isinstance(event_hooks, list):
                self.hooks[event] = event_hooks

    def _is_trusted(self) -> bool:
        return self.trust_marker.exists()

    def run_hooks(self, event: str, context: dict | None = None) -> dict:
        result = {"blocked": False, "messages": []}
        if event not in HOOK_EVENTS:
            return result
        if not self._is_trusted():
            return result

        hook_defs = self.hooks.get(event, [])
        context = context or {}
        tool_name = str(context.get("tool_name", ""))
        for hook_def in hook_defs:
            if not isinstance(hook_def, dict):
                continue

            if event != "SessionStart":
                matcher = hook_def.get("matcher")
                if matcher not in (None, "*", tool_name):
                    continue

            command = str(hook_def.get("command", "")).strip()
            if not command:
                continue

            env = dict(os.environ)
            env["HOOK_EVENT"] = event
            env["HOOK_AGENT_NAME"] = str(context.get("agent_name", ""))
            env["HOOK_AGENT_KIND"] = str(context.get("agent_kind", ""))
            env["HOOK_TOOL_NAME"] = tool_name
            env["HOOK_TOOL_INPUT"] = json.dumps(context.get("tool_input", {}), ensure_ascii=False)[:10000]
            if "tool_output" in context:
                env["HOOK_TOOL_OUTPUT"] = str(context.get("tool_output", ""))[:10000]

            try:
                proc = subprocess.run(
                    command,
                    shell=True,
                    cwd=self.workdir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                )
            except subprocess.TimeoutExpired:
                result["messages"].append(f"Hook timeout: {command}")
                continue
            except Exception as exc:
                result["messages"].append(f"Hook error: {exc}")
                continue

            stdout = (proc.stdout or "").strip()
            stderr = (proc.stderr or "").strip()
            if proc.returncode == 0:
                self._apply_json_stdout(stdout, context, result)
            elif proc.returncode == 1:
                result["blocked"] = True
                if "block_reason" not in result:
                    result["block_reason"] = stderr or "Blocked by hook"
            elif proc.returncode == 2:
                if stderr:
                    result["messages"].append(stderr)
        return result

    def _apply_json_stdout(self, stdout: str, context: dict, result: dict):
        if not stdout:
            return
        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError:
            return
        if not isinstance(payload, dict):
            return
        if "updatedInput" in payload and isinstance(payload["updatedInput"], dict):
            context["tool_input"] = payload["updatedInput"]
        additional_context = payload.get("additionalContext")
        if additional_context:
            result["messages"].append(str(additional_context))
