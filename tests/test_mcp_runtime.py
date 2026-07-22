import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.mcp_runtime import MCPConfigError
from my_novel_agent.mcp_runtime import MCPRuntime


class _FakeTool:
    def __init__(self, name: str, description: str = "", input_schema: dict = None):
        self.name = name
        self.description = description
        self.inputSchema = input_schema or {"type": "object", "properties": {}}


class _FakeConnection:
    def __init__(self, server_name: str, config: dict, tools: list, calls: list):
        self.server_name = server_name
        self.config = config
        self.tools = list(tools)
        self.calls = calls

    def connect(self):
        self.calls.append({"method": "connect", "server": self.server_name})

    def list_tools(self):
        self.calls.append({"method": "list_tools", "server": self.server_name})
        return list(self.tools)

    def call_tool(self, tool_name: str, arguments: dict):
        self.calls.append(
            {
                "method": "call_tool",
                "server": self.server_name,
                "tool": tool_name,
                "arguments": dict(arguments or {}),
            }
        )
        return {
            "content": [
                {"type": "text", "text": f"{self.server_name}:{tool_name}:{arguments.get('query')}"},
            ]
        }

    def close(self):
        self.calls.append({"method": "close", "server": self.server_name})


class MCPRuntimeTests(unittest.TestCase):
    def write_config(self, root: Path, data: dict) -> Path:
        path = root / "mcp_servers.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def test_missing_config_disables_runtime_without_connecting(self):
        with tempfile.TemporaryDirectory() as td:
            calls = []
            runtime = MCPRuntime(
                Path(td),
                config_path=Path(td) / "missing.json",
                connection_factory=lambda *_args, **_kw: calls.append("unexpected"),
            )

            result = runtime.initialize()

            self.assertFalse(result["configured"])
            self.assertEqual([], runtime.tools_for_agent("lead"))
            self.assertEqual([], calls)
            self.assertIn("configured: no", runtime.render_status())

    def test_initialize_filters_tools_by_allowed_tools_and_agents(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            config_path = self.write_config(
                root,
                {
                    "mcpServers": {
                        "demo": {
                            "enabled": True,
                            "command": "python",
                            "args": ["server.py"],
                            "allowed_agents": ["lead", "writer_agent"],
                            "allowed_tools": ["search", "read_doc"],
                        }
                    }
                },
            )
            calls = []

            def factory(server_name: str, config: dict):
                return _FakeConnection(
                    server_name,
                    config,
                    [
                        _FakeTool(
                            "search",
                            "Search documents.",
                            {"type": "object", "properties": {"query": {"type": "string"}}},
                        ),
                        _FakeTool("read_doc", "Read a document."),
                        _FakeTool("write_doc", "Write a document."),
                    ],
                    calls,
                )

            runtime = MCPRuntime(root, config_path=config_path, connection_factory=factory)
            result = runtime.initialize()
            lead_tools = runtime.tools_for_agent("lead")
            writer_tools = runtime.tools_for_agent("writer_agent")
            graph_tools = runtime.tools_for_agent("graph_explorer")

            self.assertTrue(result["configured"])
            self.assertEqual(1, result["connected_servers"])
            self.assertEqual(["mcp__demo__search", "mcp__demo__read_doc"], [tool["name"] for tool in lead_tools])
            self.assertEqual([tool["name"] for tool in lead_tools], [tool["name"] for tool in writer_tools])
            self.assertEqual([], graph_tools)
            self.assertIn("[MCP demo]", lead_tools[0]["description"])
            self.assertIn("query", lead_tools[0]["input_schema"]["properties"])
            self.assertEqual(
                [
                    {"method": "connect", "server": "demo"},
                    {"method": "list_tools", "server": "demo"},
                ],
                calls,
            )

    def test_call_tool_routes_prefixed_name_and_rejects_unauthorized_agent(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            config_path = self.write_config(
                root,
                {
                    "mcpServers": {
                        "demo": {
                            "enabled": True,
                            "command": "python",
                            "args": ["server.py"],
                            "allowed_agents": ["lead"],
                            "allowed_tools": ["search"],
                        }
                    }
                },
            )
            calls = []

            def factory(server_name: str, config: dict):
                return _FakeConnection(server_name, config, [_FakeTool("search")], calls)

            runtime = MCPRuntime(root, config_path=config_path, connection_factory=factory)
            runtime.initialize()

            output = runtime.call_tool("mcp__demo__search", {"query": "林暮晨"}, agent_name="lead")
            denied = runtime.call_tool("mcp__demo__search", {"query": "林暮晨"}, agent_name="writer_agent")

            self.assertEqual("demo:search:林暮晨", output)
            self.assertIn("Error: MCP tool not allowed for writer_agent", denied)
            self.assertEqual("call_tool", calls[-1]["method"])
            self.assertEqual("search", calls[-1]["tool"])
            self.assertEqual({"query": "林暮晨"}, calls[-1]["arguments"])

    def test_config_requires_explicit_allowed_tools(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            config_path = self.write_config(
                root,
                {
                    "mcpServers": {
                        "demo": {
                            "enabled": True,
                            "command": "python",
                            "args": ["server.py"],
                            "allowed_agents": ["lead"],
                        }
                    }
                },
            )

            runtime = MCPRuntime(root, config_path=config_path)
            with self.assertRaises(MCPConfigError):
                runtime.initialize()


if __name__ == "__main__":
    unittest.main()
