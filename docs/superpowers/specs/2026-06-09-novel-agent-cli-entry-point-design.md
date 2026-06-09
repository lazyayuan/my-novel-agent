# novel-agent CLI 入口点设计

**日期**: 2026-06-09
**状态**: 待审阅

## 目标

让用户在项目根目录直接运行 `novel-agent` 命令启动 REPL，无需输入 `python s_full.py`。

## 背景

当前启动方式：

```powershell
python s_full.py
```

需要记住入口文件名，且必须在项目根目录运行。目标是提供一个与项目名一致的 CLI 命令，类似 `claude` 之于 Claude Code。

## 方案

使用 Python 标准的 `[project.scripts]` 入口点机制。`pip install -e .` 后自动生成 `novel-agent` 可执行命令。

### 改动 1: s_full.py

将底部 `if __name__ == "__main__":` 块（第 5286-5409 行）提取为 `def main():` 函数，底部改为：

```python
def main():
    _start_repl_session()
    # ... 原有 REPL 启动代码不变 ...

if __name__ == "__main__":
    main()
```

纯重构，零行为变更。`python s_full.py` 继续可用。

### 改动 2: pyproject.toml

新增 `[project.scripts]` 段：

```toml
[project.scripts]
novel-agent = "s_full:main"
```

`pip install -e .` 会在 `.venv/Scripts/` 下生成 `novel-agent.exe`（Windows）或 `.venv/bin/novel-agent`（Unix），自动加入 PATH。

## 使用方式

```powershell
pip install -e .    # 首次执行，或代码变更后重新执行
novel-agent         # 启动 REPL
```

等价于 `python s_full.py`。`python s_full.py` 仍然可用。

## 不变量

- 仅在项目根目录可用（`.venv` 需已激活或在 PATH 中）
- REPL 行为与 `python s_full.py` 完全一致
- 不新增文件，不改变项目结构

## 验证

1. `pip install -e .` 成功
2. `novel-agent` 启动 REPL，行为与 `python s_full.py` 一致
3. `python s_full.py` 仍然可用
4. 在非项目目录运行 `novel-agent` 时行为与在项目目录运行 `python s_full.py` 一致（依赖 .env 等文件）
