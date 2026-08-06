"""工具 schema 与展示元数据声明模块（从 novel_agent.py 抽取）。

仅含纯数据定义，无编排副作用：
- VALID_MSG_TYPES / _PLATFORM_HINT：schema 依赖的常量
- TOOLS：完整工具 schema 表（含 NOVEL_AGENT_AUTO_FINALIZE 时动态追加 finalize_apply_all）
- TOOL_META：工具展示格式化元数据

TOOL_HANDLERS（与编排强耦合）留在 novel_agent.py，不随本模块迁移。
"""

import os
import re
import sys

from my_novel_agent.edit_tool import EDIT_FILE_TOOL_DEF

VALID_MSG_TYPES = {"message", "reply", "broadcast", "shutdown_request",
                   "shutdown_response", "plan_approval_response"}

_PLATFORM_HINT = "当前操作系统: Windows。请使用 Windows 命令（dir、echo、type、findstr 等），不要使用 Unix 命令（ls、cat、grep、head 等）。" if sys.platform == "win32" else f"当前操作系统: {sys.platform}。"

TOOLS = [
    {"name": "bash", "description": f"执行 shell 命令。{_PLATFORM_HINT}",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
    {"name": "read_file", "description": (
         "读取文件或目录内容。"
         "每行带行号前缀（如 `42: content`）方便引用。"
         "目录返回条目列表（子目录带 / 后缀）。"
         "输出上限 50KB，超长行截断至 2000 字符。"
         "默认从头读 2000 行；用 start_line 跳到指定行，用 limit 控制读取行数。"
         "大文件用 start_line 分段读取，避免浪费上下文。"
         "不确定路径时先用 bash 的 dir 或 ls 查找。"
     ),
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "工作区相对或绝对文件路径。"},
         "start_line": {"type": "integer", "description": "起始行号（1-based，默认 1）。用于跳转到文件指定位置。", "minimum": 1},
         "limit": {"type": "integer", "description": "从 start_line 起最多读取的行数（默认 2000）。", "minimum": 1},
     }, "required": ["path"]}},
    {"name": "write_file", "description": "写入文件内容（覆盖）。",
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "工作区相对或绝对文件路径。"},
         "content": {"type": "string", "description": "写入文件的完整文本内容。"}
     }, "required": ["path", "content"]}},
    EDIT_FILE_TOOL_DEF,
    {"name": "get_ledger_brief", "description": "获取当前活跃和锁定的小说账本摘要，用于规划参考。",
     "input_schema": {"type": "object", "properties": {
         "current_chapter": {"type": "string", "description": "当前章节 ID，CH-### 格式，如 CH-002。"},
         "ledger_types": {"type": "array", "description": "账本类型过滤，省略则返回所有类型。可选值: desire / cost / info_gap。", "items": {"type": "string", "enum": ["desire", "cost", "info_gap"]}},
         "include_locked": {"type": "boolean", "description": "是否同时返回锁定账本，默认 true。", "default": True}
     }, "required": ["current_chapter"]}},
    {"name": "update_ledgers", "description": "章节完成后批量更新小说账本。",
     "input_schema": {"type": "object", "properties": {"chapter_id": {"type": "string", "description": "章节 ID，CH-### 格式。"}, "actions": {"type": "array", "description": "账本操作列表，每个元素含 action/ledger_id/chapter_id 等字段。", "items": {"type": "object"}}}, "required": ["chapter_id", "actions"]}},
    {"name": "resolve_character_ids", "description": "将角色中文名或别名解析为 characters/base 下的角色 ID。",
     "input_schema": {"type": "object", "properties": {"names": {"type": "array", "description": "角色中文名或别名列表，如 [\"林沐辰\", \"老林\"]。", "items": {"type": "string"}}}, "required": ["names"]}},
    {"name": "get_character_cards", "description": "按角色 ID 读取 characters/base 下的 Markdown 角色卡。",
     "input_schema": {"type": "object", "properties": {"character_ids": {"type": "array", "description": "角色 ID 列表，如 [\"lin_muchen\"]。", "items": {"type": "string"}}}, "required": ["character_ids"]}},
    {"name": "validate_character_card_updates", "description": "校验角色卡更新操作（不写文件）。",
     "input_schema": {"type": "object", "properties": {"chapter_id": {"type": "string"}, "actions": {"type": "array", "items": {"type": "object"}}}, "required": ["chapter_id", "actions"]}},
    {"name": "update_character_cards", "description": "将审核通过的角色卡操作写入 base 卡。",
     "input_schema": {"type": "object", "properties": {"chapter_id": {"type": "string"}, "actions": {"type": "array", "items": {"type": "object"}}}, "required": ["chapter_id", "actions"]}},
    {"name": "init_graph_schema", "description": "创建 Neo4j 图谱约束和索引，可选仅重置当前项目命名空间。",
     "input_schema": {"type": "object", "properties": {"reset_project": {"type": "boolean"}}}},
    {"name": "update_graph", "description": "执行受控图谱更新。支持的操作: upsert_node / upsert_relationship / replace_current_state / record_belief / record_info_gap / link_ledger_ref。",
     "input_schema": {"type": "object", "properties": {"actions": {"type": "array", "description": "操作列表，每个元素为一个操作对象，含 op 字段指定操作类型。", "items": {"type": "object"}}}, "required": ["actions"]}},
    {"name": "dryrun_graph_actions", "description": "试执行图谱操作（不落盘）。全部通过返回 {ok: true}；有失败时只返回失败的操作及原因。不传 actions 参数即可全量验证 finalization 草案中的所有 graph_actions；传入 actions 时只验证传入的部分。",
     "input_schema": {"type": "object", "properties": {"actions": {"type": "array", "description": "操作列表，格式同 update_graph。省略不传时自动加载 finalization 草案中的全部 graph_actions 进行全量验证。", "items": {"type": "object"}}}}},
    {"name": "graph_read_cypher", "description": "执行受控只读 Cypher 查询图谱数据，项目作用域隔离。",
     "input_schema": {"type": "object", "properties": {
         "cypher": {"type": "string", "description": "只读 Cypher 查询语句。"},
         "params": {"type": "object", "description": "查询参数字典。"},
         "limit": {"type": "integer", "description": "可选最大返回行数。"}
     }, "required": ["cypher"]}},
    {"name": "shift_story_date", "description": "按天数偏移计算小说内日期。",
     "input_schema": {"type": "object", "properties": {
         "base_date": {"type": "string", "description": "基准日期，YYYY-MM-DD 格式，如 2003-04-01。"},
         "offset_days": {"type": "integer", "description": "偏移天数，负值表示更早的日期。"},
         "day_part": {"type": "string", "description": "可选时段，保留在结果中。", "enum": ["early_morning", "morning", "noon", "afternoon", "evening", "night", "late_night"]}
     }, "required": ["base_date", "offset_days"]}},
    {"name": "compare_story_time", "description": "比较两个小说时间点，返回先后顺序和天数差。",
     "input_schema": {"type": "object", "properties": {
         "a": {"description": "小说时间点，可以是含 calendar_date/day_part/clock_time 的对象，或如 '2003-04-01 morning' 的字符串。"},
         "b": {"description": "小说时间点，可以是含 calendar_date/day_part/clock_time 的对象，或如 '2003-04-05 evening' 的字符串。"}
     }, "required": ["a", "b"]}},
    {"name": "calculate", "description": "安全计算算术表达式，不执行代码。",
     "input_schema": {"type": "object", "properties": {
         "expression": {"type": "string", "description": "算术表达式，支持 +, -, *, /, //, %, ** 和括号。"}
     }, "required": ["expression"]}},
    {"name": "validate_timeline_order", "description": "校验草案时间点的主线顺序问题和软警告。",
     "input_schema": {"type": "object", "properties": {
         "timepoints": {"type": "array", "description": "待校验的 TimePoint 属性对象列表。", "items": {"type": "object"}},
         "chapter_id": {"type": "string", "description": "可选章节 ID 过滤，CH-### 格式。"},
         "timeline_id": {"type": "string", "description": "时间线 ID，默认 TL-MAIN。", "default": "TL-MAIN"}
     }}},
    {"name": "TodoWrite", "description": "更新任务跟踪列表。传入 todo 条目列表，恰好一条状态为 in_progress。示例: {\"todos\": [{\"content\": \"写大纲\", \"status\": \"in_progress\", \"activeForm\": \"正在写大纲\"}]}",
     "input_schema": {"type": "object", "properties": {"todos": {"type": "array", "description": "todo 条目列表，每个条目含 content、status、activeForm 三个字段。", "items": {"type": "object", "properties": {"content": {"type": "string", "description": "任务描述。"}, "status": {"type": "string", "description": "状态：pending（未开始）、in_progress（进行中）、completed（已完成）。", "enum": ["pending", "in_progress", "completed"]}, "activeForm": {"type": "string", "description": "status 为 in_progress 时的进行时动词短语，如「正在写大纲」。"}}, "required": ["content", "status", "activeForm"]}}}, "required": ["todos"]}},
    {"name": "task", "description": "派生子代理执行独立探索或任务。",
     "input_schema": {"type": "object", "properties": {"prompt": {"type": "string", "description": "子代理任务描述。"}, "agent_type": {"type": "string", "description": "代理类型。", "enum": ["Explore", "general-purpose"]}}, "required": ["prompt"]}},
    {"name": "ask_user", "description": "向用户提出澄清问题并等待回答。",
     "input_schema": {"type": "object", "properties": {
         "question": {"type": "string", "description": "必须在继续前回答的问题。"},
         "context": {"type": "string", "description": "可选的简短上下文，说明为何需要此问题。"},
         "options": {"type": "array", "description": "候选答案文本列表，作为选项展示给用户。", "items": {"type": "string"}}
     }, "required": ["question"]}},
    {"name": "load_skill", "description": "按名称加载专项知识。",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string", "description": "当前上下文中可用的技能名称。"}}, "required": ["name"]}},
    {"name": "compress", "description": "手动压缩对话上下文。",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "background_run", "description": "在后台线程中执行命令。",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string", "description": "要执行的命令。"}, "timeout": {"type": "integer", "description": "超时秒数。"}}, "required": ["command"]}},
    {"name": "check_background", "description": "查询后台任务状态。",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "string", "description": "后台任务 ID。"}}}},
    {"name": "task_create", "description": "创建持久文件任务（1-3 个）。支持批量：一次调用创建带依赖链的多个任务，用 blocked_by_ref 引用批内前序任务（0-based 索引），handler 自动解析为真实 ID。blocked_by 只要求依赖 ID 存在，不要求已完成。指定 owner 后队友会自动认领，无需 send_message。创建完整条链后即可结束本轮，不要轮询等待。",
     "input_schema": {"type": "object", "properties": {
         "chapter_id": {"type": "string", "description": "任务关联的章节 ID（如 CH-003）。整批共享，必填。"},
         "tasks": {"type": "array", "description": "任务列表（1-3 个）。每个 item 必填 subject/context，可选 owner/blocked_by/blocked_by_ref。",
          "maxItems": 3, "minItems": 1, "items": {"type": "object", "properties": {
             "subject": {"type": "string", "description": "简短任务标题。"},
             "context": {"type": "string", "description": "任务执行所需的完整上下文：背景事实、相关约束、验收标准。必填，不得为空。"},
             "owner": {"type": "string", "description": "可选归属队友名称，如 plan_agent/writer_agent/graph_agent。"},
             "blocked_by": {"type": "array", "description": "外部已存在的真实任务 ID 列表。blocked_by 只要求依赖 ID 存在，不要求已完成。", "items": {"type": "integer"}},
             "blocked_by_ref": {"type": "array", "description": "批内 0-based 索引引用（如 [0] 依赖本批第 0 个任务）。只能引用已创建的前序任务（ref_idx < 当前索引）。", "items": {"type": "integer"}},
          }, "required": ["subject", "context"]}},
     }, "required": ["chapter_id", "tasks"]}},
    {"name": "task_get", "description": "按 ID 获取任务详情。",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "integer", "description": "task_create 返回的任务 ID。", "minimum": 1}}, "required": ["task_id"]}},
    {"name": "task_update", "description": "更新任务状态或依赖。",
     "input_schema": {"type": "object", "properties": {
         "task_id": {"type": "integer", "description": "要更新的任务 ID。", "minimum": 1},
         "status": {"type": "string", "description": "可选状态转换。", "enum": ["pending", "in_progress", "completed", "deleted"]},
         "add_blocked_by": {"type": "array", "description": "追加到 blockedBy 的任务 ID 列表。", "items": {"type": "integer"}},
         "remove_blocked_by": {"type": "array", "description": "从 blockedBy 移除的任务 ID 列表。", "items": {"type": "integer"}}
     }, "required": ["task_id"]}},
    {"name": "task_list", "description": "列出所有任务。",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "spawn_teammate", "description": "创建持久自主队友。",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string", "description": "队友名称。"}, "role": {"type": "string", "description": "队友角色。"}, "prompt": {"type": "string", "description": "初始指令。"}}, "required": ["name", "role", "prompt"]}},
    {"name": "list_teammates", "description": "列出所有队友。",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "send_message", "description": "向队友发送消息。blocking=true 仅在查询 graph_agent 图谱事实时使用（需要同步拿到结果），其他场景无需阻塞等待。",
     "input_schema": {"type": "object", "properties": {
         "to": {"type": "string", "description": "接收方队友名称。"},
         "content": {"type": "string", "description": "消息正文。"},
         "msg_type": {"type": "string", "description": "消息类型。reply 表示回复，message 表示普通消息。", "enum": list(VALID_MSG_TYPES), "default": "message"},
         "blocking": {"type": "boolean", "description": "是否等待对方回复。默认 false。超时 360 秒。", "default": False}
     }, "required": ["to", "content"]}},
    {"name": "read_inbox", "description": "读取并清空 lead_agent 的收件箱。",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "broadcast", "description": "向所有队友广播消息。",
     "input_schema": {"type": "object", "properties": {"content": {"type": "string", "description": "广播内容。"}}, "required": ["content"]}},
    {"name": "shutdown_request", "description": "请求队友关闭。",
     "input_schema": {"type": "object", "properties": {"teammate": {"type": "string", "description": "目标队友名称。"}}, "required": ["teammate"]}},
    {"name": "restart_teammate", "description": "重启指定队友并保留其对话上下文。",
     "input_schema": {"type": "object", "properties": {"teammate": {"type": "string", "description": "目标队友名称。"}, "start_in_idle": {"type": "boolean", "description": "是否以空闲模式重启。默认 true（等待新任务）。设为 false 则立即继续之前的工作。"}}, "required": ["teammate"]}},
    {"name": "plan_approval", "description": "审批计划请求。",
     "input_schema": {"type": "object", "properties": {"request_id": {"type": "string", "description": "计划请求 ID。"}, "approve": {"type": "boolean", "description": "是否批准。"}, "feedback": {"type": "string", "description": "可选反馈意见。"}}, "required": ["request_id", "approve"]}},
    {"name": "idle", "description": "结束当前 lead turn（等价 end_turn）。当你已经派发任务/发出消息且当前没有可推进工作时调用此工具，避免空转浪费请求次数。teammate 调用时会进入空闲阶段等待新消息/任务。",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "claim_task", "description": "认领任务。",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "integer"}}, "required": ["task_id"]}},
]

if os.getenv("NOVEL_AGENT_AUTO_FINALIZE"):
    TOOLS.append({
        "name": "finalize_apply_all",
        "description": "整体落盘当前章节的所有 finalization actions（ledger → cards → graph）。落盘完成后自动清理 action 文件，允许开始新章节创作。",
        "input_schema": {"type": "object", "properties": {}},
    })

TOOL_META = {
    "read_file": {
        "formatter": lambda kwargs: (
            f"读取 {kwargs.get('path', '')}"
            + (
                f" (lines {s}-{s + l - 1})"
                if (s := kwargs.get("start_line")) and (l := kwargs.get("limit"))
                else f" (lines {s}+)"
                if (s := kwargs.get("start_line"))
                else f" (first {kwargs['limit']} lines)"
                if kwargs.get("limit")
                else ""
            )
        ),
        "display": lambda result: (
            (m.group(1) if (m := re.search(r"<type>(.*?)</type>", result)) else "")
            + " "
            + (m.group(1) if (m := re.search(r"<path>(.*?)</path>", result)) else "")
        ).strip() if "<path>" in (result or "") else None,
    },
    "write_file": {
        "formatter": lambda kwargs: f"写入 {os.path.basename(kwargs.get('path', ''))}",
    },
    "edit_file": {
        "formatter": lambda kwargs: f"编辑 {os.path.basename(kwargs.get('path', ''))}",
    },
    "bash": {
        "formatter": lambda kwargs: f"执行命令: {str(kwargs.get('command', ''))[:40]}",
    },
    "background_run": {
        "formatter": lambda kwargs: f"后台执行: {str(kwargs.get('command', ''))[:40]}",
    },
    "check_background": {
        "formatter": lambda kwargs: "检查后台任务",
    },
    "get_ledger_brief": {
        "formatter": lambda kwargs: "获取账本摘要",
    },
    "update_ledgers": {
        "formatter": lambda kwargs: f"更新账本: {kwargs.get('chapter_id', '')}",
    },
    "resolve_character_ids": {
        "formatter": lambda kwargs: f"解析角色: {', '.join((kwargs.get('names') or [])[:3])}",
    },
    "get_character_cards": {
        "formatter": lambda kwargs: f"读取角色卡: {', '.join((kwargs.get('character_ids') or [])[:3])}",
    },
    "validate_character_card_updates": {
        "formatter": lambda kwargs: f"校验角色卡: {kwargs.get('chapter_id', '')}",
    },
    "update_character_cards": {
        "formatter": lambda kwargs: f"更新角色卡: {kwargs.get('chapter_id', '')}",
    },
    "update_graph": {
        "formatter": lambda kwargs: "更新图谱",
    },
    "init_graph_schema": {
        "formatter": lambda kwargs: "初始化图谱 schema",
    },
    "shift_story_date": {
        "formatter": lambda kwargs: f"日期偏移: {kwargs.get('base_date', '')} {kwargs.get('offset_days', '')}天",
    },
    "compare_story_time": {
        "formatter": lambda kwargs: "比较时间",
    },
    "calculate": {
        "formatter": lambda kwargs: f"计算: {str(kwargs.get('expression', ''))[:30]}",
    },
    "validate_timeline_order": {
        "formatter": lambda kwargs: "校验时间线",
    },
    "TodoWrite": {
        "formatter": lambda kwargs: "更新待办",
    },
    "task_create": {
        "formatter": lambda kwargs: f"创建任务 x{len(kwargs.get('tasks', []))}: {', '.join(str(t.get('subject', ''))[:20] for t in kwargs.get('tasks', [])[:3])}"
    },
    "task_get": {
        "formatter": lambda kwargs: f"查看任务 #{kwargs.get('task_id', '')}",
    },
    "task_update": {
        "formatter": lambda kwargs: f"更新任务 #{kwargs.get('task_id', '')}",
    },
    "task_list": {
        "formatter": lambda kwargs: "查看任务列表",
    },
    "claim_task": {
        "formatter": lambda kwargs: f"认领任务 #{kwargs.get('task_id', '')}",
    },
    "task": {
        "formatter": lambda kwargs: "委派子代理",
    },
    "ask_user": {
        "formatter": lambda kwargs: f"提问: {str(kwargs.get('question', ''))[:40]}",
    },
    "send_message": {
        "formatter": lambda kwargs: f"发送消息给 {kwargs.get('to', '')}" + (" [blocking]" if kwargs.get("blocking") else ""),
    },
    "read_inbox": {
        "formatter": lambda kwargs: "检查收件箱",
    },
    "broadcast": {
        "formatter": lambda kwargs: "广播消息",
    },
    "spawn_teammate": {
        "formatter": lambda kwargs: f"创建队友: {kwargs.get('name', '')}",
    },
    "list_teammates": {
        "formatter": lambda kwargs: "查看队友列表",
    },
    "shutdown_request": {
        "formatter": lambda kwargs: f"关闭队友: {kwargs.get('teammate', '')}",
    },
    "restart_teammate": {
        "formatter": lambda kwargs: f"重启队友: {kwargs.get('teammate', '')}",
    },
    "plan_approval": {
        "formatter": lambda kwargs: f"审批计划: {kwargs.get('request_id', '')}",
    },
    "load_skill": {
        "formatter": lambda kwargs: f"加载技能: {kwargs.get('name', '')}",
    },
    "compress": {
        "formatter": lambda kwargs: "压缩上下文",
    },
    "idle": {
        "formatter": lambda kwargs: "进入空闲",
    },
}