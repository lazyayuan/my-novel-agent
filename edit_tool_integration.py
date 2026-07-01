"""
edit_tool 集成示例 - 展示如何在 NovelAgent 中使用新的 edit_file 工具
"""

from edit_tool import edit_file, EDIT_FILE_TOOL_DEF


# ============================================================
# 方式1: 直接调用
# ============================================================

def example_direct_call():
    """直接调用 edit_file 函数"""
    # 假设有一个测试文件
    test_file = "test_edit_sample.txt"

    # 先创建文件
    with open(test_file, "w", encoding="utf-8") as f:
        f.write("""\
第一章 开始

这是一个测试文件。
主人公走在路上。
他看到了一个奇怪的建筑。

第二章 继续

故事继续发展。
""")

    # 测试1: 精确匹配
    result = edit_file(test_file, "主人公走在路上。", "主角漫步在街道上。")
    print("Test 1:", result)

    # 测试2: 模糊匹配（缩进不同）
    result = edit_file(
        test_file,
        "他看到了一个奇怪的建筑。",  # LLM 可能没有缩进
        "他发现了一座神秘的古堡。",
    )
    print("Test 2:", result)

    # 清理
    import os
    os.remove(test_file)


# ============================================================
# 方式2: 注册到工具系统
# ============================================================

def create_tool_handler(workdir: str):
    """创建工具处理函数，可用于注册到 agent 的工具系统"""

    def handle_edit_file(**kwargs) -> str:
        return edit_file(
            path=kwargs["path"],
            old_string=kwargs["old_string"],
            new_string=kwargs["new_string"],
            replace_all=kwargs.get("replace_all", False),
            workdir=workdir,
        )

    return handle_edit_file


# ============================================================
# 方式3: 替换 s_full.py 中的 run_edit
# ============================================================

"""
在 s_full.py 中替换现有的 run_edit 函数：

1. 导入新的 edit_file:
   from edit_tool import edit_file

2. 替换 run_edit 函数:
   def run_edit(path: str, old_string: str, new_string: str,
                replace_all: bool = False, role: str = "lead") -> str:
       # 权限检查（保留原有逻辑）
       try:
           target = safe_path(path)
       except ValueError as exc:
           return f"Error: {exc}"
       result = check_permission(PERMISSIONS_CONFIG, role, "write", target, WORKDIR)
       if not result.allowed:
           return f"Error: {result.reason or _WRITE_DENY_DEFAULT}"

       # 使用新的 edit_file
       return edit_file(path, old_string, new_string, replace_all, workdir=str(WORKDIR))

3. 工具定义可以直接使用 EDIT_FILE_TOOL_DEF:
   from edit_tool import EDIT_FILE_TOOL_DEF

   # 替换现有的 edit_file 工具定义
   TOOLS = [
       ...
       EDIT_FILE_TOOL_DEF,
       ...
   ]
"""


if __name__ == "__main__":
    example_direct_call()
