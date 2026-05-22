#!/usr/bin/env python3
"""Optional MCP tool runtime for NovelAgent."""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any


MCP_PREFIX = "mcp__"
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


class MCPConfigError(RuntimeError):
    """Raised when local MCP configuration is invalid."""


def _value(obj: Any, key: str, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _as_string_list(value: Any, *, field_name: str) -> list[str]:
    if not isinstance(value, list):
        raise MCPConfigError(f"{field_name} must be a list")
    result = [str(item).strip() for item in value if str(item).strip()]
    if not result:
        raise MCPConfigError(f"{field_name} must not be empty")
    return result


def _is_enabled(config: dict) -> bool:
    value = config.get("enabled", True)
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "off", "no"}
    return bool(value)


def _validate_name(kind: str, name: str):
    if not name:
        raise MCPConfigError(f"{kind} name is required")
    if "__" in name or not _SAFE_NAME.match(name):
        raise MCPConfigError(f"Invalid {kind} name: {name}")


def _tool_input_schema(tool: Any) -> dict:
    schema = _value(tool, "inputSchema", None)
    if schema is None:
        schema = _value(tool, "input_schema", None)
    if isinstance(schema, dict):
        return dict(schema)
    return {"type": "object", "properties": {}}


def _flatten_tool_result(result: Any) -> str:
    if result is None:
        return ""
    if isinstance(result, str):
        return result

    content = _value(result, "content", None)
    if isinstance(content, list):
        parts = []
        for item in content:
            text = _value(item, "text", None)
            if text is not None:
                parts.append(str(text))
                continue
            parts.append(json.dumps(item, ensure_ascii=False, default=str))
        return "\n".join(parts)

    structured = _value(result, "structuredContent", None)
    if structured is None:
        structured = _value(result, "structured_content", None)
    if structured is not None:
        return json.dumps(structured, ensure_ascii=False, default=str)

    return json.dumps(result, ensure_ascii=False, default=str)


class SDKStdioMCPConnection:
    """Synchronous wrapper around the official async stdio MCP client."""

    def __init__(self, server_name: str, config: dict):
        self.server_name = server_name
        self.config = dict(config or {})
        self.command = str(self.config.get("command") or "").strip()
        self.args = [str(arg) for arg in (self.config.get("args") or [])]
        self.env = {**os.environ, **dict(self.config.get("env") or {})}
        self.cwd = str(self.config.get("cwd") or "").strip() or None
        self.timeout_seconds = float(self.config.get("timeout_seconds") or 30)

        self._loop = None
        self._thread = None
        self._ready = threading.Event()
        self._startup_error = None
        self._exit_stack = None
        self._session = None

    def connect(self):
        if self._thread and self._thread.is_alive() and self._session is not None:
            return
        self._ready.clear()
        self._startup_error = None
        self._thread = threading.Thread(target=self._thread_main, name=f"mcp-{self.server_name}", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=self.timeout_seconds):
            raise RuntimeError(f"MCP server '{self.server_name}' did not initialize before timeout")
        if self._startup_error is not None:
            raise self._startup_error

    def list_tools(self):
        self.connect()
        return self._run(self._session.list_tools()).tools

    def call_tool(self, tool_name: str, arguments: dict):
        self.connect()
        return self._run(self._session.call_tool(tool_name, arguments=arguments or {}))

    def close(self):
        loop = self._loop
        thread = self._thread
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(loop.stop)
        if thread is not None and thread.is_alive():
            thread.join(timeout=self.timeout_seconds)
        self._thread = None
        self._loop = None
        self._session = None

    def _thread_main(self):
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._async_start())
        except Exception as exc:
            self._startup_error = exc
            self._ready.set()
            loop.close()
            return
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(self._async_close())
            loop.close()

    async def _async_start(self):
        try:
            from mcp import ClientSession
            from mcp import StdioServerParameters
        except ImportError:
            from mcp.client.session import ClientSession
            from mcp.client.stdio import StdioServerParameters
        from mcp.client.stdio import stdio_client

        if not self.command:
            raise RuntimeError(f"MCP server '{self.server_name}' command is required")

        params = StdioServerParameters(
            command=self.command,
            args=self.args,
            env=self.env,
            cwd=self.cwd,
        )
        self._exit_stack = AsyncExitStack()
        read, write = await self._exit_stack.enter_async_context(stdio_client(params))
        self._session = await self._exit_stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()

    async def _async_close(self):
        if self._exit_stack is not None:
            await self._exit_stack.aclose()
        self._exit_stack = None
        self._session = None

    def _run(self, coro):
        if self._loop is None:
            raise RuntimeError(f"MCP server '{self.server_name}' is not connected")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=self.timeout_seconds)


class MCPRuntime:
    """Load configured MCP tools and expose them through role-aware allowlists."""

    def __init__(self, workdir: Path, config_path: Path = None, connection_factory=None):
        self.workdir = Path(workdir)
        self.config_path = Path(config_path) if config_path else self.workdir / "config" / "mcp_servers.json"
        self._connection_factory = connection_factory or SDKStdioMCPConnection
        self.configured = False
        self.last_error = ""
        self._clients = {}
        self._tool_routes = {}
        self._agent_tools = {}
        self._server_status = {}

    def initialize(self) -> dict:
        self.close()
        self.configured = False
        self.last_error = ""
        if not self.config_path.exists():
            return self.status_snapshot()

        data = json.loads(self.config_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise MCPConfigError("MCP config must be a JSON object")
        servers = data.get("mcpServers", {})
        if not isinstance(servers, dict):
            raise MCPConfigError("mcpServers must be an object")

        self.configured = True
        for server_name, raw_config in servers.items():
            server_name = str(server_name).strip()
            _validate_name("server", server_name)
            config = dict(raw_config or {})
            if not _is_enabled(config):
                self._server_status[server_name] = {"enabled": False, "connected": False, "tool_count": 0}
                continue
            self._validate_server_config(server_name, config)
            client = self._connection_factory(server_name, config)
            try:
                client.connect()
                raw_tools = client.list_tools()
            except Exception as exc:
                self._server_status[server_name] = {
                    "enabled": True,
                    "connected": False,
                    "tool_count": 0,
                    "error": str(exc),
                }
                self.last_error = str(exc)
                continue

            allowed_tools = set(config["allowed_tools"])
            expose_all_tools = "*" in allowed_tools
            allowed_agents = set(config["allowed_agents"])
            agent_tools = []
            for tool in raw_tools:
                tool_name = str(_value(tool, "name", "")).strip()
                _validate_name("tool", tool_name)
                if not expose_all_tools and tool_name not in allowed_tools:
                    continue
                schema = self._to_agent_tool(server_name, tool_name, tool)
                agent_tools.append(schema)
                self._tool_routes[schema["name"]] = {
                    "server": server_name,
                    "tool": tool_name,
                    "allowed_agents": allowed_agents,
                }

            self._clients[server_name] = client
            for agent_name in sorted(allowed_agents):
                self._agent_tools.setdefault(agent_name, []).extend(agent_tools)
            self._server_status[server_name] = {
                "enabled": True,
                "connected": True,
                "tool_count": len(agent_tools),
                "allowed_agents": sorted(allowed_agents),
            }

        return self.status_snapshot()

    def close(self):
        for client in list(self._clients.values()):
            try:
                client.close()
            except Exception:
                pass
        self._clients = {}
        self._tool_routes = {}
        self._agent_tools = {}
        self._server_status = {}

    def tools_for_agent(self, agent_name: str) -> list[dict]:
        tools = self._agent_tools.get(str(agent_name or "").strip(), [])
        return [dict(tool) for tool in tools]

    def call_tool(self, tool_name: str, arguments: dict = None, *, agent_name: str = "lead") -> str:
        tool_name = str(tool_name or "").strip()
        agent_name = str(agent_name or "lead").strip()
        if not self.is_mcp_tool(tool_name):
            return f"Error: Not an MCP tool: {tool_name}"
        route = self._tool_routes.get(tool_name)
        if not route:
            return f"Error: Unknown MCP tool: {tool_name}"
        if agent_name not in route["allowed_agents"]:
            return f"Error: MCP tool not allowed for {agent_name}: {tool_name}"
        client = self._clients.get(route["server"])
        if client is None:
            return f"Error: MCP server not connected: {route['server']}"
        try:
            result = client.call_tool(route["tool"], dict(arguments or {}))
        except Exception as exc:
            return f"Error: MCP tool call failed: {exc}"
        return _flatten_tool_result(result)

    def status_snapshot(self) -> dict:
        connected = sum(1 for item in self._server_status.values() if item.get("connected"))
        tool_count = sum(int(item.get("tool_count") or 0) for item in self._server_status.values())
        return {
            "configured": self.configured,
            "config_path": str(self.config_path),
            "connected_servers": connected,
            "tool_count": tool_count,
            "servers": dict(self._server_status),
            "last_error": self.last_error,
        }

    def render_status(self) -> str:
        state = self.status_snapshot()
        lines = [
            f"configured: {'yes' if state['configured'] else 'no'}",
            f"config_path: {state['config_path']}",
            f"connected_servers: {state['connected_servers']}",
            f"tool_count: {state['tool_count']}",
        ]
        for name, server in sorted(state["servers"].items()):
            status = "connected" if server.get("connected") else "disabled" if not server.get("enabled") else "error"
            line = f"- {name}: {status}, tools={int(server.get('tool_count') or 0)}"
            if server.get("allowed_agents"):
                line += f", agents={','.join(server['allowed_agents'])}"
            if server.get("error"):
                line += f", error={server['error']}"
            lines.append(line)
        if state["last_error"]:
            lines.append(f"last_error: {state['last_error']}")
        return "\n".join(lines)

    @staticmethod
    def is_mcp_tool(tool_name: str) -> bool:
        return str(tool_name or "").startswith(MCP_PREFIX)

    def _validate_server_config(self, server_name: str, config: dict):
        command = str(config.get("command") or "").strip()
        if not command:
            raise MCPConfigError(f"{server_name}.command is required")
        if "args" in config and not isinstance(config.get("args"), list):
            raise MCPConfigError(f"{server_name}.args must be a list")
        config["allowed_agents"] = _as_string_list(config.get("allowed_agents"), field_name=f"{server_name}.allowed_agents")
        config["allowed_tools"] = _as_string_list(config.get("allowed_tools"), field_name=f"{server_name}.allowed_tools")

    def _to_agent_tool(self, server_name: str, tool_name: str, tool: Any) -> dict:
        prefixed = f"{MCP_PREFIX}{server_name}__{tool_name}"
        description = str(_value(tool, "description", "") or "").strip()
        if description:
            description = f"[MCP {server_name}] {description}"
        else:
            description = f"[MCP {server_name}] External MCP tool."
        return {
            "name": prefixed,
            "description": description,
            "input_schema": _tool_input_schema(tool),
        }
