章节索引（Chapter Index）：

路径：`chapters/index.md`

## 写入规则（仅writer_agent）

写完章节文件后、写 ledger 草案前，立即向 `chapters/index.md` 追加本章条目。格式：

```markdown
## CH-### 章节标题
一到两句话概括本章核心事件和走向。悬念/未解问题单独一句。
涉及角色：角色A、角色B
关键变化：简述本章最重要的状态/关系转变
```

- 概览 3-5 行，侧重"发生了什么 + 留下了什么悬念"，不做主题分析。
- 如果 `chapters/index.md` 不存在，创建它并写入第一个条目。
- 追加到文件末尾，不修改已有条目。

## 探索规则（plan_agent / writer_agent）

当你需要了解前文脉络（如"某关系是怎么发展来的""之前具体发生了什么"），而图谱只能给出结论性快照时：

1. 先通过 `send_message(blocking=true, to="graph_agent")` 查图谱。
2. 如果图谱信息不够具体（缺少过程、缺少细节），派 sub_agent 探索索引：
   - 使用 `task` + `agent_type="Explore"`。
   - 委派包必须包含：要回答的所有问题（一次性列完，不要分多次派）、已知线索（图谱给的结构化事实）。
   - sub_agent 工作流：读 `chapters/index.md` → 定位相关章节 → 读对应章节原文 → 返回整理好的事实摘要。
3. 如果 `chapters/index.md` 不存在或缺少目标章节条目，sub_agent 直接读对应章节原文。
4. sub_agent 的最终回复即为结果，不需要写临时文件。
