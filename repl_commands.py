from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ReplCommand:
    usage: str
    description: str
    insert_text: Optional[str] = None

    def __post_init__(self):
        if self.insert_text is None:
            object.__setattr__(self, "insert_text", self.usage)


REPL_COMMANDS = [
    ReplCommand("/", "显示所有可用命令。"),
    ReplCommand("/model", "显示当前模型、默认模型和可用模型。"),
    ReplCommand("/model use <model_id>", "切换后续请求使用的模型，并写回模型配置。", "/model use "),
    ReplCommand("/novel status", "显示当前小说工作区状态。"),
    ReplCommand("/novel list", "列出已归档的小说工作区。"),
    ReplCommand("/novel new [name]", "归档当前工作区并创建新小说。"),
    ReplCommand("/novel restore <archive-id>", "归档当前工作区并恢复指定归档。", "/novel restore "),
    ReplCommand("/session current", "显示当前运行会话信息。"),
    ReplCommand("/session list", "列出已有运行日志会话。"),
    ReplCommand("/session show <session-id>", "查看指定会话日志摘要。", "/session show "),
    ReplCommand("/session new", "提交当前记忆并开启新的运行会话。"),
    ReplCommand("/session switch <session-id>", "切换到指定会话，恢复其对话历史。", "/session switch "),
    ReplCommand("/mcp status", "显示 MCP 服务器和工具加载状态。"),
    ReplCommand("/memory status", "显示 OpenViking 记忆运行状态。"),
    ReplCommand("/memory commit", "手动提交当前会话记忆。"),
    ReplCommand("/memory on", "启用 OpenViking 记忆。"),
    ReplCommand("/memory off", "禁用 OpenViking 记忆。"),
    ReplCommand("/questions", "列出等待用户回答的问题。"),
    ReplCommand("/answer <question_id> <answer>", "回答指定待处理问题。", "/answer "),
    ReplCommand("/compact", "手动触发上下文压缩。"),
    ReplCommand("/tasks", "列出任务板全部任务。"),
    ReplCommand("/team", "列出固定队友状态。"),
    ReplCommand("/inbox", "查看 lead_agent 收件箱。"),
    ReplCommand("/chapter_status", "显示章节终稿流程状态。"),
    ReplCommand("/chapter_done CH-### chapters/chapter_N.md", "创建章节终稿审阅任务。", "/chapter_done "),
    ReplCommand("/finalize_apply CH-###", "应用已审阅的章节终稿草案。", "/finalize_apply "),
    ReplCommand("/finalize_retry_graph CH-###", "重试终稿流程里的图谱落盘。", "/finalize_retry_graph "),
    ReplCommand("/finalize_skip CH-### <reason>", "跳过指定章节终稿流程并记录原因。", "/finalize_skip "),
    ReplCommand("/msg <text>", "在 agent 执行期间发送消息（自动注入下轮请求）。", "/msg "),
]


def render_repl_command_help() -> str:
    usage_width = max(len(command.usage) for command in REPL_COMMANDS)
    lines = ["Available commands:"]
    for command in REPL_COMMANDS:
        lines.append(f"  {command.usage.ljust(usage_width)}  {command.description}")
    return "\n".join(lines)
