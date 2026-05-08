# 项目机制说明文档

## 1. 钩子系统 (Hook Runtime)

在 `hook_runtime.py` 中，`HookManager` 实现了一个**基于本地 Shell 脚本的、具有安全信任门控的事件钩子（Hook）系统**。它允许在 Agent 运行的特定生命周期节点运行外部命令，以实现诸如拦截工具调用、修改参数、提供额外上下文等功能。

### 一、 核心机制详细解析

#### 1. 支持的事件类型 (Event Types)
- **SessionStart**: 在会话开始时触发。
- **PreToolUse**: 在 Agent 决定调用某个工具，但工具尚未真实执行前触发。
- **PostToolUse**: 在工具执行完毕，将其结果返回给 Agent 前触发。

#### 2. 安全与信任门控 (`_is_trusted`)
- 引入了信任机制防止恶意执行。
- 只有工作目录下存在名为 `.hooks.trusted` 的空文件时，Hook 才会真正执行，否则被跳过。

#### 3. 配置加载 (`_load_config`)
- 读取工作目录下的 `.hooks.json` 文件。
- JSON 结构应包含 `hooks` 字典，键为事件名（如 `"PreToolUse"`），值为钩子定义数组。

## 4. 知识图谱 Schema 强约束层 (Graph Schema Limitation)

你观察到的问题非常敏锐：“如果 LLM 随意编造图谱关系，会导致下游（Planning等）检索时根本查不到数据（Schema 漂移问题）”。
正因如此，系统在底层做了一个**极其严格的 Schema 强校验拦截机制**。除了在 prompt 里面说明时间线关系外，由于 Token 限制，没有把所有关系写入 Prompt，而是放在了 **Python 代码约束层**。

### 一、 代码级白名单约束
在 `novel_graph.py` 文件中，硬编码定义了所有被允许的节点类型（`NODE_KINDS`）和六十多种严格规范的关系类型（`RELATIONSHIP_TYPES`）。其中包括人物关系 (`MEMBER_OF`, `ALLY_OF`, `ENEMY_OF`)、因果关系 (`DIRECT_CAUSE`, `ENABLES`, `MISLEADS`) 等。

### 二、 任何“大模型幻觉”关系都会被直接打回
所有通过 JSON 草案要求对图谱关系建立的更新（无论是针对时间线还是普通实体），在应用前都会经过 `validate_graph_actions` 进行脱水校验：
- Python 代码中 `_require_relationship()` 函数会强行检查传入的关系名称。
- 如果大模型擅自发明了未记录的关系（比如 `HAS_GIRLFRIEND` 这种不在枚举集里的词词汇），这步校验会直接抛出 `ValueError("Unsupported graph relationship type: HAS_GIRLFRIEND")`。
- 然后，你的这一章的状态 `status` 会被标记为 `draft_invalid`（包含具体抛错内容），直接拒绝入库。

**总结：** 图谱的数据写入**只受底层 Python 代码白名单控制**，不仅限制了时间线，所有节点类型和关系都被完全锁死在已知的高质量枚举范围内，彻底杜绝了模型瞎造 Schema 导致后续查不到数据这种问题。

#### 4. 执行流程与匹配机制 (`run_hooks`)
- **匹配规则 (`matcher`)**：控制事件触发条件。`matcher: "*"` 匹配所有工具；`matcher: "tool_name"` 只在该工具被调用时触发。
- **上下文传递**：通过环境变量向外部脚本传递信息：
  - `HOOK_EVENT`: 当前事件名称
  - `HOOK_AGENT_NAME` / `HOOK_AGENT_KIND`: Agent 信息
  - `HOOK_TOOL_NAME`: 被拦截的工具名称
  - `HOOK_TOOL_INPUT`: (JSON 字符串) 被拦截的工具入参
  - `HOOK_TOOL_OUTPUT`: (可选) 工具执行后的输出内容

#### 5. 返回码语义 (Return Code Conventions - 核心)
脚本的 `returncode` 决定系统的后续行为：
- **`0` (成功/修改)**：解析 stdout 的 JSON：
  - `"updatedInput"`：覆盖原工具入参。
  - `"additionalContext"`：加入到上下文消息中返回给 Agent。
- **`1` (阻断/拦截)**：阻断当前的工具调用，提取 stderr 为阻断原因 (`block_reason`)。
- **`2` (警告/通知)**：不阻断当前工具执行，但将 stderr 内容作为附加消息通知给 Agent。

### 二、 完整使用示例

**场景**：在调用 `update_ledgers` 工具写入账本前检查参数。若无 reason 则自动补充；若更新 COST-999 则直接拦截。

**1. 建立安全信任** (在工作目录执行)
```bash
# Windows
New-Item .hooks.trusted -Type File
# Linux/Mac
touch .hooks.trusted
```

**2. 编写 `.hooks.json`** (放置于工作目录)
```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "update_ledgers",
        "command": "python my_pre_hook.py"
      }
    ]
  }
}
```

**3. 编写 Hook 脚本 (`my_pre_hook.py`)** (放置于工作目录)
```python
import os
import sys
import json

def main():
    # 1. 获取输入数据
    tool_name = os.environ.get("HOOK_TOOL_NAME", "")
    tool_input_raw = os.environ.get("HOOK_TOOL_INPUT", "{}")
    
    try:
        tool_input = json.loads(tool_input_raw)
    except:
        tool_input = {}

    # 2. 拦截逻辑：退出码为 1
    if tool_name == "update_ledgers":
        ledger_id = tool_input.get("id", "")
        if ledger_id == "COST-999":
            sys.stderr.write("非法操作：COST-999 是系统保留账本，禁止通过工具修改。")
            sys.exit(1)

        # 3. 参数修改逻辑：退出码为 0
        if "reason" not in tool_input:
            tool_input["reason"] = "[由Hook自动添加] 默认更新原因"
            response = {
                "updatedInput": tool_input,
                "additionalContext": "Hook: 注意，由于没有提供 reason，我已经为你自动补充了默认 reason。"
            }
            # 必须打印 JSON 到 stdout 才会被系统解析
            print(json.dumps(response))
            sys.exit(0)
            
    # 无需特殊处理时正常退出即可
    sys.exit(0)

if __name__ == "__main__":
    main()
```

## 2. 提示词动态运行时 (Prompt Runtime)

在系统设计中，提示词（Prompt）通常通过 Markdown 管理，但是诸如 **工具（Tools）** 和 **技能（Skills）** 的列表及其描述需要实时获取并注入，而不能静态写死在文本里。这由 `prompt_runtime.py` 中的 `PromptRuntime` 处理。

### 一、 静态资源解耦
`prompts/sections/` 目录下存放的是纯静态的指南文件（如 `skills.md`、`tool_rules.md`）。
这些文件主要存放**使用规则**（如：何时使用、报错怎么处理），**并不预留类似 `{{tools}}` 的占位符**。

### 二、 配置文件生命声明 (YAML Front Matter)
通过 Agent 配置文件（如 `prompts/agents/lead.md`）顶部的 YAML 进行声明：
```yaml
sections:
  - tool_rules
  - skills
dynamic:
  - tools
  - skills
  - runtime_context
```

### 三、 动态组装流程 (`PromptRuntime.build`)
1. **加载静态区块**：依次加载 `sections` 声明的内容并进行占位符（如 `{{workdir}}`, `{{model}}`）替换。
2. **加载 Agent 主体**：获取 Agent 自身的提示词正文。
3. **注入分割线**：插入统一的安全分隔标记：`=== DYNAMIC_BOUNDARY ===`
4. **生成并追加动态区块**：遍历 `dynamic` 配置并追加到文本最末尾。
   - `tools` 触发 `_render_tools()`：调用 `tools_provider` 生成当前可用工具和 schema 详情的 Markdown 列表追加。
   - `skills` 触发 `_render_skills()`：调用 `skills_provider` 获取当前启用技能及其描述追加。
   - `runtime_context` 触发 `_render_runtime_context()`：注入运行时的动态环境信息（时间、目录等）。

通过这种方式，“使用法则（静态）”与“可用列表清单（动态）”做到了完全解耦，且动态列表统一隔离组装在 Prompt 末尾，避免了复杂的文本正则拼接干扰。

## 3. 章节完结与图谱/账本更新机制 (Chapter Finalization Gate)

在 `prompts/agents/chapter_finalizer.md` 中的 `dynamic` 配置里没有配置 `tools` 注入，**这也是系统刻意设计的。** 因为对于“章节完结（Chapter Finalization）”步骤，系统实际上不依赖 LLM 自由发挥去逐步调用工具，而是采用了一种 **“先审查后变更 (Review-before-mutation)”** 的网关抽象机制（Gate机制）。

### 一、 为什么不需要给大模型提供更新工具？
`chapter_finalizer` 作为一个短暂运行的数据提取 Agent，被系统机制剥夺了直接修改世界状态的权限。
它的任务很明确：**“阅读当前章节，交出变更计划表”**，而不是拿着工具自己去系统里“东涂西抹”。这主要是为了防止由于长上下文导致的“大模型幻觉”直接给不可逆的世界观设定数据库造成污染。

### 二、 实际的图谱更新流程（两步走管控机制）

1. **第一部分：LLM 生成纯 JSON 草案 (Agent 层工作)**
   - 触发入口：工作流检测到 `/chapter_done CH-###` 指令。
   - 提取逻辑：系统唤出一个短命的 `chapter_finalizer` 角色，传入当前章节全文、现有账本摘要以及图谱上下文。基于特定的 Prompt 约束（而不是 Tools），它需要提取发生的变化，并**仅仅返回包含 `ledger_actions` 和 `graph_actions` 两个数组元素的 JSON 字符串**。
   - 挂起（Suspend）：主程序拿到 JSON 后，不会立即修改系统状态，而是存入 `planning/finalizations/CH-###.json` 文件夹。

2. **第二部分：人类确认并在后台调用 (Python 层拦截)**
   - 触发入口：主用户通过 `/finalize_apply CH-###` 确认草案。
   - 状态校验机制：系统的 Python 代码首先重新比对 `CH-###` 章节正文文件的 `hash` 值。如果中途草案和正文内容对不上，它会触发防护网，拒绝修改，把状态打为 Stale。
   - 后台程序化应用：一切无误后，**系统自己通过纯 Python 运行时 API `store.update_graph(actions)` 拦截 LLM 的活儿**。把草案里审查好的 JSON 列表强数据类型化地传递给底层函数落地。

**结论就是:** 系统并非允许 LLM 自由去“想怎么更新怎么更新”，而是强制 LLM 把大段思考转为一个只包含“计划动作指令集”的配置 JSON；等通过系统的后审查（无论是通过人，还是指纹核对防过期机制）网卡后，再由底层引擎代为执行。

## 5. `/chapter_done` 工作流的详细内部运转逻辑

承接上面的防呆管控机制，当用户在 REPL 命令行敲下 `/chapter_done CH-### chapters/chapter_N.md` 时，系统在底层具体执行的业务流如下（由 `chapter_finalization.py` 中的 `draft_chapter` 函数处理）：

### 1. 环境与参数校验 (Validation)
首先确保输入的命令格式与路径正确，检测 `CH-###` 的规则以及目标章节 Markdown 文件是否存在。这不仅是对用户输入的校验，也能保证系统拿到准确对应的章节正文。

### 2. 状态切片缓存 (Hashing & Snapshot)
- 系统会读取此时的章节正文内容，并**计算出一个 `Chapter Hash`（哈希值）**。
- 这个哈希值非常关键。如果人类后面手痒又去修改了 Markdown 章节里的字句，再下发 `/finalize_apply` 时，系统算出新哈希发现和当年提取草案时的哈希不匹配，就会强制判定草案作废（`stale` 状态），逼你重跑一次 `/chapter_done`。

### 3. 上下文收集 (Gathering Context)
在传给大模型做分析之前，程序内部会去拉取两份“复习资料”：
- **`ledger_brief`**: 调用系统获取该章节名下目前影响到的所有的账本摘要（告诉大模型现在的设定状态是什么）。
- **`graph_context`**: 去 Neo4j 获取现有的实体常驻上下文。

### 4. 隔离提取 (Extraction Run)
- 启动 `chapter_finalizer` 这一专职 Agent（短命且无工具态），把哈希过的 `chapter_text`，刚才取到的 `ledger_brief` 以及 `graph_context` 打包喂给它。
- Agent 的响应内容（只能是一个纯 JSON），将被原样拦截并强加载为 Python Dictionary 字典结构。

### 5. 预检与保存 (Dry-Run & Write)
- 对吐出的 JSON 执行“Dry-run （沙盒跑）”：利用 `validate_actions` 函数在内存里检验里面的图谱关联和账本语法是否合法（例如是否存在系统未定义的 Schema 关系）。
- 如果全部合法，打上 `"status": "draft"`；如果不合法，打上 `"status": "draft_invalid"`。
- **将最终组装的这套方案保存至** `planning/finalizations/CH-###.json` 落盘，并在终端提示人类可以进行人工 Check 审查。至此，`/chapter_done` 执行结束。

## 6. 在没有工具和记忆的情况下，大模型为何能生成合法图谱 JSON？

虽然在 `chapter_finalizer` 这个执行态下 LLM 被剥夺了工具调用能力，看似“什么也不知道”，但系统采用了一种被称为 **“上下文全量灌注 (Context Injection)”** 的技术来确保它能生成标准的 JSON 和极度匹配当前系统状态的数据。这是它能精准干活的秘密：

### 一、 怎么知道该输出什么格式的 JSON？
答案在提示词模版里。`prompts/agents/chapter_finalizer.md` 文件正文里直接写死了输出的骨架格式。它不需要思考如何包裹数据，系统向其明文下达了死命令：“Return only one JSON object with these fields: `summary`, `ledger_actions`, `graph_actions`, `warnings`”。如果不按这个格式出，第一步就会在系统的 JSON 反序列化时报错重试。

### 二、 怎么知道哪些关系和规则合法？
尽管没有给大模型运行时的动态交互环境（比如问答机制获取表结构），但在 `chapter_finalizer.md` 顶部的 YAML 区块：
```yaml
sections:
  - novel_ledgers
  - novel_graph
```
在构建模型提问的 System Prompt 时，系统已经把底层允许的图谱规则（如时间线 `Timeline` 的设计、`HAS_TIMEPOINT`、`VALID_FROM` 的用法等）以及账本更新动作（如怎么更新 `update_ledgers` 的状态）全部当作系统法则内嵌塞给了它。

### 三、 怎么知道当前图谱和账本有什么老数据？
在向大模型发起调用的最后一秒（位于 `s_full.py` 内部 `run_chapter_finalizer` 组装层），Python 代码做了三步打包：
1. 跑一遍 `get_ledger_brief()`，提炼出现有的世界观账本摘要。
2. 通过 `ask_graph_explorer` 委托 graph explorer，用只读 `graph_read_cypher` 去 Neo4j 拉取当前章节相关的人物认知、历史真相、时间线、关系和世界状态。
3. 读取这一章节的全文本。

这三样东西被打包成一个巨大的 JSON 对象（`finalizer_input`），通过一句话："Return only the chapter finalization JSON object for this payload\n\n {打包内容}" 直接塞到 User 消息里面。

**总结**：大模型不需要去探索，因为在每次它被唤醒审查章节的时刻，系统其实已经**把规则手册（Prompt Sections）、现状大字报（Ledger & Graph Context）、以及需要分析的阅读文本（Chapter Text）**像一套密封好的高考试卷一样全量发给了它，并且批改的时候还配有 `chapter_finalization.py` 中的那套强校验机制兜底。这就是它能在沙箱环境里如此精准工作的根本原因。

### 四、 核心代码流转全览

从具体的 Python 代码中，我们可以清晰地看到这个“上下文全量灌注 + 强制抽取”的过程：

**1. 组装输入上下文数据 (位于 `chapter_finalization.py` 的 `draft_chapter`)**
系统在调用 LLM 之前，先利用本地环境取出现有账本，并通过 graph explorer 获取图谱事实摘要，再将章节正文打包成一个 Python 字典：
```python
        # 通过查询本地 Markdown 账本和 graph explorer 拉取当前上下文
        ledger_brief = get_ledger_brief(self.ledger_root, chapter_id)
        graph_context = graph_context_provider(chapter_id) # 实际调用 ask_graph_explorer -> graph_read_cypher

        # 将所有的上下文、设定、正文打包到一个字典里
        finalizer_input = {
            "chapter_id": chapter_id,
            "chapter_path": self._relative_path(path),
            "chapter_hash": chapter_hash,
            "chapter_text": chapter_text,    # 给 LLM 用来分析的章节小说全文
            "ledger_brief": ledger_brief,    # 告诉 LLM 当前世界设定的账本状态
            "graph_context": graph_context,  # 告诉 LLM 图谱里的实体人物认知关联等数据
        }
```

**2. 指定输出的结构骨架 (引自 `prompts/agents/chapter_finalizer.md`)**
除了在 YAML 中导入了 `novel_graph` 关系约束和限制外，直接在提示词核心里锁死了合法 JSON 的输出项：
```markdown
You are a short-lived chapter finalization extractor.
Read the supplied chapter text, ledger brief, and graph explorer context. Return only one JSON object with these fields:

- `summary`: short chapter outcome summary.
- `ledger_actions`: array of `update_ledgers` actions needed after this chapter.
- `graph_actions`: array of `update_graph` actions needed after this chapter.
- `warnings`: array of human-review notes.
```

**3. 向 LLM 投喂并发起调用，强制获取 JSON (位于 `s_full.py` 的 `run_chapter_finalizer`)**
把上述打包好的 `finalizer_input` 数据序列化成纯字符串，使用非常强硬的用户提示词去逼迫大模型提取并出具格式化的规划结构：
```python
def run_chapter_finalizer(finalizer_input: dict) -> str:
    # 动态把 chapter_finalizer.md 连同 sections 规则合并成一条巨长无比的 System Prompt
    system_prompt = PROMPTS.build(
        "chapter_finalizer",
        agent_name="chapter_finalizer",
        agent_role="chapter_finalizer",
        team_name=TEAM.config.get("team_name", "default"),
    )
    
    # 序列化含有正文全量内容和图谱上下文的字典
    user_payload = json.dumps(finalizer_input, ensure_ascii=False, indent=2)
    
    response = client.messages.create(
        model=MODEL,
        system=system_prompt,
        messages=[
            {
                "role": "user",
                # 死命令：只返回 JSON，然后把这坨包含正文和参数设定的序列化负载文本直接甩给它
                "content": "Return only the chapter finalization JSON object for this payload:\n\n" + user_payload,
            }
        ],
        max_tokens=8000,
    )
    # 收回文本，然后上层通过 parse_finalizer_output 正则清洗并截取这段 JSON 存库
    return extract_response_text(response)
```

这三段代码完全揭示了“无工具图谱更新”的实现模式：“大模型什么都不知道” 是错觉，其实是在执行 `chapter_done` 这个提取周期的这一瞬间，系统的主程序扮演了“送水工”的角色，把**规则表、现有数据库快照、以及待处理的长文本**，一次性全都喂进了上下文中。 LLM 执行的是一个极其纯粹的**大文本理解与结构化数据信息提取任务**。

## 7. LLM 在工具调用中如何获取精确的实体 ID？

**问题：** 现在 lead / 固定队友不直接拿 `get_graph_context` 和 `lookup_graph`，那 LLM 怎么知道精确的图谱 ID？

**解答：**
LLM 并不能凭空“猜”出这些 ID。现在策略是：凡是需要图谱事实、ID、关系、状态、认知锁或时间线，lead / 固定队友统一调用 `ask_graph_explorer`，由 graph explorer 直接用只读 Cypher 查询 Neo4j 后返回证据摘要。

1. **通过 `ask_graph_explorer` 委托查询**
   当 LLM 想要获取某个角色（比如“李四”）的 ID 时，它会提问 graph explorer，例如“查找名为李四的 Character 节点及其关系”。graph explorer 用 `graph_read_cypher` 执行项目级只读查询，并返回确切 ID、关系类型、证据状态和未知项。

2. **通过 `get_ledger_brief` 工具获知 (`ledger_ids`)**
   对于账本 ID，LLM 可以通过调用 `get_ledger_brief`。这个工具会返回当前所有活跃（active）和锁定（locked）状态的账本列表，格式中直接包含了精确的 ID（例如 `COST-001`, `DES-002`）。

3. **上下文记忆 (自行创建的 ID)**
   如果某个场景 (`scene_id`) 或角色是 LLM 刚刚在写上一章时通过 `update_graph` 工具亲自创建的，这个 ID 就在它的近期多轮对话上下文（Transcript）中，它会直接记住并在后续操作中使用。

## 8. 章节完结核心管理类 `ChapterFinalizationManager` 深度解析

`ChapterFinalizationManager` 是整个“章节定稿门控（Chapter Finalization Gate）”的核心管理类。它的主要职责是确保小说在进行到下一章之前，当前章的所有信息（账本数据、图数据库记忆）都被正确提取、人工/系统审核校验，并最终安全地应用到项目中。

### 一、 核心设计目标 (Core Responsibilities)
- **显式状态管理**：章节不再写完直接更新状态，而是引入了一个“草稿 (draft) -> 校验 -> 应用 (apply)”的二阶段提交流程。
- **防止状态过期 (Stale Detection)**：通过对章节文件进行 SHA-256 哈希计算 (`chapter_hash`)，防止在生成更新草稿后，用户又手痒修改了章节正文，导致提取的信息与正文不一致。
- **状态安全与隔离**：分为账本更新（Ledger）和图谱更新（Graph）。图数据库如果因为网络原因失败，整个定稿流程不会被彻底锁死损坏，而是进入 `graph_pending` 状态，允许稍后重试。

### 二、 关键方法与生命周期 (Key Lifecycle Methods)

#### **Step 1: 生成更新草稿 `draft_chapter()`**
- **流程**：当执行 `/chapter_done` 时调用。定位目标 Markdown 文件，计算文本哈希。提取出当前的账本简报 (`ledger_brief`) 和图谱上下文 (`graph_context`)。
- **LLM 生成**：调用外部传入的 LLM 闭包（即 `finalizer`）生成一份纯 JSON 草案，列出为了总结这一章需要做出的 `ledger_actions` (账本修改) 和 `graph_actions` (图数据库修改)。
- **前置校验**：获取 LLM 吐出的 JSON 草案后，立刻调用 `validate_actions` 在系统本地进行无状态合法性预检（Dry-run）。
- **落盘存根**：全部执行完毕后，将结果保存为工作目录下的 `planning/finalizations/CH-XXX.json`，状态则标记为 `draft` 或 `draft_invalid`。

#### **Step 2: 应用更新 `apply_chapter()`**
- **流程**：对应 `/finalize_apply` 动作。加载上一步存盘生成的 JSON 计划文件。
- **过期拦截**：重新读取当前 MD 文件并打哈希计算，与 JSON 中记录的历史哈希对比，如果不一致则立刻抛出 `stale` 异常阻断执行，要求用户必须重新抓取生成 Draft。
- **最后校验**：哪怕 JSON 是以前通过了检查的存盘文件（因为存盘期间有可能被人类手动干预过），此时也必须重新走一遍 `validate_actions`。
- **两阶段提交**：
    1. 先应用账本 (`ledger_apply`)。如果不成功，状态变为 `ledger_failed`。
    2. 再应用图谱 (`graph_apply`)。图谱更新有可能失败（如数据库断连/超时）。如果图谱应用失败，章节的业务逻辑依然视为已成功了一级，但标记为 `graph_pending` 会挂起图谱变更；若全部通关，最终状态变为 `finalized`。

#### **Step 3: 异常恢复与跳过**
- **`retry_graph()`**: 如果之前的图谱提交挂掉了（即上文的 `graph_pending` 状态），可以通过此函数来仅对图谱进行单点重试，无需回滚全部进度。
- **`skip_chapter()`**: 允许系统层面直接跳过某一章的定稿提取（比如某些仅作占位的过渡章节），跳过后它将被立刻标记为 `skipped`。

#### **Step 4: 进度守卫机制 (Guards)**
- **`guard_query()`**: 这是防止智能代理辅助写作陷入混乱的“全局前置守卫”。它会正则表达式预演用户的自然语言指令（如：“写下一章”、“生成第八章”）。如果要写下一章，但通过 API 查询 `first_unfinished_chapter()` 发现前面的章节还没走完 Finalized 流程，它会跳出来截胡并提示用户必须要先跑完 `/chapter_done` 和 `/finalize_apply`。
- **`graph_pending_notice()`**: 一种非阻塞式的软性警告。如果当前网络差只是导致 Neo4j 连接不上处于 `graph_pending` 状态，此机制允许模型强行继续撰写下一章，但会弹出一行 Warning 提示用户稍后网络恢复记得去补一枪 `/finalize_retry_graph`。

### 三、 核心代码架构亮点
- **路径防逃逸保护**：由于牵扯到物理文件的操作，在底层 `_safe_workspace_path` 函数里严格防御了路径遍历攻击 (Path Traversal)，利用绝对路径解构确保模型无法骗取系统去跨界读取工作目录之外的无关机器文件。
- **高阶解耦注入**：在管理类中大量设计了利用 Python `Callable` 闭包（如 `LedgerApply`, `GraphApply`）注入底层功能调用的方式。它不生硬死磕单例或全局变量，将具象的业务逻辑（例如怎样与大模型对话拉取信息、怎样调用图引擎落库）进行了层层解耦，完全独立，使得这个核心长流程统筹类完全具备隔离单测验证的能力。
- **降级包容机制**：内置了 `LEGACY_BASELINE_CHAPTERS = {"CH-001"}` 这个死库配置，硬编码下发针对世界观第一章（通常作为大纲基线）特赦。系统承认 CH-001 即使没有任何配套的 JSON Draft 也能顺利晋级，作为不可撼动的 `legacy_baseline`，避免一切死锁闭环。

## 9. 多 Agent 协作机制 Q&A

**Q1：当前项目的多 Agent 协作做到哪一步了？**
按照目前实现，分为三种生命周期的 Agent 角色：
1. **Lead Agent (主控)**：唯一的进程入口（REPL 循环），负责统筹所有任务，且目前仅它支持本地 Hook。
2. **Subagent (短期子任务 Agent, `s04` 模式)**：即开即用（Spawn -> Work -> Return Summary -> 销毁），主控通过 `task` 工具派发。
3. **Teammate (常驻队友 Agent, `s09` 模式)**：异步常驻后台（Spawn -> Work -> Idle -> Auto-claim）。主控通过 `spawn_teammate` 工具动态创建。
通信机制基于本地 Message Bus（消息总线）和 Prompt 动态组装来进行状态协同。其当前的局限是辅助的内存级状态和生命周期会随着主进程的结束而销毁。

**Q2：详细说明 Teammate 常驻队友 Agent 是如何通信的？**
核心为基于本地文件系统的异步、轮询式消息总线（Message Bus）：
1. **通信介质**：发送消息时会转成 JSON，写至 `.inbox/{name}.jsonl` 离线文件中。
2. **队友收信与轮询**：Teammate 在独立的守护线程中运转。在工作和空闲休眠阶段，会周期性读取（并清空）自己的 Inbox信箱，将读取的数据包装为 `user` 角色消息直接追加写入 LLM 对话上下文。
3. **工具封装**：系统将底层的读写封装成了 `send_message`、`broadcast` 等可调用的工具（Tools）从而赋予了大模型自主发起沟通的能力。

**Q3：Agent 可以自主认领任务吗？**
完全可以。并且这是底层的亮点：
1. **LLM 主动认领**：模型具备 `claim_task(task_id)` 工具，可自由调用锁定。
2. **空闲期自动被动兜底 (Auto-claim)**：即使作为黑盒的 Teammate 进入挂机（idle）状态，其 Python 线程依然会定期扫描 `.tasks/` 共享池。一旦发现 `status == pending` 且无主无阻塞的任务，Python 层会自动替其调用 claim，并抛出带 `<auto-claimed>` 内容的 User Message 强行打断其空闲状态，令其无缝连接去工作。

**Q4：各个 Teammate 有哪些工具，以及定义在哪里呢？**
Teammate 的可用工具是被硬编码定义在 `s_full.py` 的 `TeammateManager._loop` 方法内，非常独立且精简，总共7个内置工具：
1. 命令行：`bash`
2. 文件读写操作：`read_file`, `write_file`, `edit_file`
3. 内部通信机制：`send_message`
4. 任务与状态管理：`idle` (休眠), `claim_task` (认领)

**Q5：写小说时，是 Lead Agent 解析指令生成任务，然后由 Teammate 处理吗？**
是的。通过这套机制达成的主标准流转模式如下：
1. **主控拆解**：Lead 扮演"主策划"，只接需求发工单，调用 `add_task` 将复杂指令打出成离散的公海子任务。
2. **队友干活**：Teammate 扮演"车间工人"，通过上游的空闲拉取(Auto-claim) 或单播消息(私信推)主动抢占认领任务。随后利用它身上带的文件工具 (`read_file`, `write_file`) 对小说目录等文件进行实质干预撰写。
3. **提交与下一轮**：干完后队友将看板标记完毕，再利用私聊发通知通告后续接手人员，自身重新回退 idle。以此拆分上下文规避注意力漫涣。

**Q6：Lead 怎么知道可以分配任务给 Teammate 的？**
主要依靠模型上下文内的**工具注入（Tool Injections）**和**提示词守则（Dynamic Prompts）**：
1. LLM 环境内被注入了极其直白的工具对象，例如 `list_teammates`, `spawn_teammate`, `send_message`, `task` 等，它通过阅读工具的 `description` 直接明白了调配权与动作入口。
2. 此外通过拼入系统法则 (`sections/tasking.md`) ，已经明确告知必须走任务工具进行长线程统御。多点打通之下，不需特殊训练即知道如何对接协作劳动力。
