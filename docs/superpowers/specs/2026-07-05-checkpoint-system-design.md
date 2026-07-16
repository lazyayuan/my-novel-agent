# 检查点系统设计

## 概述

本设计为小说写作系统添加检查点（记录点）功能，允许用户保存当前小说状态（包括文件和图谱数据），并在需要时回溯到之前的检查点。

## 架构设计

创建独立的 `checkpoint_manager.py` 模块，包含 `CheckpointManager` 类，负责检查点的创建、列出和回溯。该模块依赖现有的 `novel_graph.py` 和 `novel_workspace.py`，但保持独立。

## 组件设计

### CheckpointManager 类

主要方法：

1. `create_checkpoint(name: str) -> dict`
   - 创建检查点
   - 参数：`name` - 用户自定义名称
   - 返回：检查点信息

2. `list_checkpoints() -> List[dict]`
   - 列出所有检查点
   - 返回：检查点列表

3. `restore_checkpoint(checkpoint_id: str, backup_current: bool = True) -> dict`
   - 回溯到检查点
   - 参数：
     - `checkpoint_id` - 检查点ID
     - `backup_current` - 是否备份当前状态
   - 返回：操作结果

4. `_export_graph_to_json() -> dict`
   - 导出图谱数据为JSON
   - 返回：图谱数据

5. `_import_graph_from_json(data: dict) -> dict`
   - 从JSON导入图谱数据
   - 参数：`data` - 图谱数据
   - 返回：操作结果

6. `_copy_novel_files() -> dict`
   - 复制小说文件
   - 返回：复制结果

7. `_restore_novel_files(checkpoint_id: str) -> dict`
   - 恢复小说文件
   - 参数：`checkpoint_id` - 检查点ID
   - 返回：恢复结果

## 数据流设计

### 创建检查点

1. 用户输入名称
2. 生成检查点ID（格式：`<timestamp>-<slugified-name>`）
3. 创建目录结构：
   ```
   .checkpoints/
   └── <checkpoint_id>/
       ├── manifest.json
       ├── files/
       │   ├── chapters/
       │   ├── ledgers/
       │   ├── characters/
       │   └── planning/
       └── graph.json
   ```
4. 复制小说文件到 `files/` 目录
5. 导出图谱数据为 `graph.json`
6. 创建 `manifest.json` 记录元数据

### 列出检查点

1. 读取 `.checkpoints/` 目录下的所有 `manifest.json`
2. 返回检查点列表，包含：
   - 检查点ID
   - 名称
   - 创建时间
   - 类型（checkpoint 或 backup）
   - 是否包含图谱数据
   - 文件数量

### 回溯到检查点

1. 询问用户是否备份当前状态
2. 如果备份，先创建当前状态的备份（使用特殊名称如 `backup-before-restore-<timestamp>`）
   - 备份检查点与普通检查点格式相同，但会在manifest中添加`"type": "backup"`字段
   - 备份检查点会出现在检查点列表中，用户可以像管理普通检查点一样管理它
3. 从检查点恢复小说文件
4. 从检查点恢复图谱数据
5. 返回操作结果

## 错误处理

1. **图谱导出失败**：捕获异常，记录错误，继续创建检查点（但标记为不完整）
2. **图谱导入失败**：捕获异常，记录错误，回滚到备份状态（如果创建了备份）
3. **文件复制失败**：捕获异常，记录错误，继续创建检查点（但标记为不完整）
4. **检查点不存在**：抛出明确错误
5. **检查点损坏**：抛出明确错误，建议删除

## 命令集成

在 `repl_commands.py` 中添加三个新命令：

1. `/checkpoint create <name>` - 创建检查点
2. `/checkpoint list` - 列出检查点
3. `/checkpoint restore <checkpoint_id>` - 回溯到检查点

在 `s_full.py` 中添加命令处理逻辑，调用 `CheckpointManager` 的相应方法。

## 测试设计

1. **单元测试**：测试 `CheckpointManager` 的各个方法
2. **集成测试**：测试与 `novel_graph.py` 和 `novel_workspace.py` 的集成
3. **错误场景测试**：测试各种错误情况
4. **性能测试**：测试大型图谱的导出/导入性能

## 依赖关系

- `novel_graph.py`：用于图谱数据的导出和导入
- `novel_workspace.py`：用于小说文件的管理
- `pathlib`：用于文件路径操作
- `json`：用于JSON数据的序列化和反序列化
- `shutil`：用于文件复制

## 目录结构

```
.checkpoints/
├── <checkpoint_id_1>/
│   ├── manifest.json
│   ├── files/
│   │   ├── chapters/
│   │   ├── ledgers/
│   │   ├── characters/
│   │   └── planning/
│   └── graph.json
├── <checkpoint_id_2>/
│   ├── manifest.json
│   ├── files/
│   │   └── ...
│   └── graph.json
└── ...
```

## manifest.json 格式

```json
{
  "checkpoint_id": "20260705123456-before-battle",
  "name": "before-battle",
  "created_at": "2026-07-05T12:34:56Z",
  "type": "checkpoint",
  "graph_exported": true,
  "file_count": 42,
  "description": "战斗前的状态"
}
```

**类型说明**：
- `checkpoint`：用户手动创建的检查点
- `backup`：系统在回溯前自动创建的备份

## 图谱导出格式

图谱数据导出为JSON格式，包含：

1. **节点**：所有GraphNode节点及其属性
2. **关系**：所有关系及其属性
3. **约束和索引**：数据库schema信息

```json
{
  "nodes": [...],
  "relationships": [...],
  "constraints": [...],
  "indexes": [...]
}
```

## 实现注意事项

1. **线程安全**：确保检查点操作是线程安全的
2. **原子性**：尽量保证操作的原子性，失败时回滚
3. **性能**：对于大型图谱，考虑分批导出/导入
4. **兼容性**：确保检查点格式的向后兼容性
5. **清理**：提供删除检查点的功能

## 未来扩展

1. **检查点标签**：支持为检查点添加标签
2. **检查点比较**：比较两个检查点的差异
3. **自动检查点**：在特定操作（如章节完成）时自动创建检查点
4. **云存储**：支持将检查点存储到云存储服务
5. **增量备份**：支持增量备份以减少存储空间