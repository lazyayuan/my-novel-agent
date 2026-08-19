# Novel Agent Context

本项目的长期记忆按 agent 归属隔离；未声明归属的记忆是可被所有 agent 召回的共享记忆。

## 记忆

**记忆归属**：一条长期记忆可归属于 `lead_agent`、`plan_agent`、`writer_agent` 或 `graph_agent`；归属决定哪些 agent 可以召回它。
_Avoid_: 角色短名、运行时槽位

**共享记忆**：没有声明记忆归属的长期记忆，所有 agent 都可以召回。
_Avoid_: 全局专属记忆

**记忆召回**：agent 从共享记忆和自身归属的记忆中选择当前任务相关的内容。
_Avoid_: 跨角色全量记忆
