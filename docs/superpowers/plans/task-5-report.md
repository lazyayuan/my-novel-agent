# Task 5: 路径加载逻辑（双层查找）

## 状态：完成

## 变更摘要

为 config 和 prompts 文件添加"workdir 优先 → 包内兜底"的双层查找逻辑。

### 修改的文件

1. **src/my_novel_agent/permissions.py** -- `load_permissions` 新增 `package_dir` 参数，workdir 下无 `config/permissions.json` 时回退到包内路径
2. **src/my_novel_agent/model_runtime.py** -- `ModelRuntime.__init__` 新增 `package_dir` 参数，双层查找 `config/models.json`；`switch_model` 始终写入 workdir 路径（避免写入只读包目录）
3. **src/my_novel_agent/prompt_runtime.py** -- `PromptRuntime.__init__` 新增 `package_dir` 参数，双层查找 `prompts/` 目录
4. **src/my_novel_agent/s_full.py** -- 新增 `PKG_DIR = Path(__file__).resolve().parent`，三个构造调用均传入 `package_dir=PKG_DIR`

### 设计要点

- 所有 `package_dir` 参数均为 `Path | None`，默认 `None`，完全向后兼容
- `switch_model` 的写入路径硬编码为 `self.workdir / "config" / "models.json"`，并确保父目录存在，防止写入包内只读目录

## 验证

- 包导入验证通过（`permissions`, `model_runtime`, `prompt_runtime` 三个模块）
- 现有单元测试因使用旧式导入路径（`from permissions import ...`）而失败，属于测试迁移范畴，非本次改动引入

## Commit

```
51c7cb2 feat: config/prompts 双层查找（workdir 优先 → 包内兜底）
```
