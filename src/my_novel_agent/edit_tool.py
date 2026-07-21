"""
edit_file 工具 - 参照 opencode 实现的多策略模糊匹配编辑器

提供 9 种匹配策略，让 LLM 的"大致正确"也能成功编辑文件。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Generator

from my_novel_agent.file_lock import get_file_lock_manager


# ============================================================
# 行尾符处理
# ============================================================

def normalize_line_endings(text: str) -> str:
    """统一转为 \\n"""
    return text.replace("\r\n", "\n")


def detect_line_ending(text: str) -> str:
    """检测文件使用的行尾符"""
    return "\r\n" if "\r\n" in text else "\n"


def convert_line_ending(text: str, ending: str) -> str:
    """转换行尾符为目标格式"""
    if ending == "\n":
        return normalize_line_endings(text)
    return normalize_line_endings(text).replace("\n", "\r\n")


# ============================================================
# BOM 处理
# ============================================================

@dataclass
class BomResult:
    bom: bool
    text: str


def split_bom(text: str) -> BomResult:
    """剥离 BOM 标记"""
    if text.startswith("﻿"):
        return BomResult(bom=True, text=text[1:])
    return BomResult(bom=False, text=text)


def join_bom(text: str, bom: bool) -> str:
    """添加 BOM 标记"""
    return f"﻿{text}" if bom else text


def read_file_with_bom(path: Path) -> BomResult:
    """读取文件并处理 BOM"""
    content = path.read_text(encoding="utf-8")
    return split_bom(content)


# ============================================================
# Replacer 类型定义
# ============================================================

# Replacer: (content, find) -> Generator[str, None, None]
# 每个 replacer 是一个生成器，yield 匹配到的文本片段
Replacer = Callable[[str, str], Generator[str, None, None]]


# ============================================================
# Levenshtein 编辑距离
# ============================================================

def levenshtein(a: str, b: str) -> int:
    """计算两个字符串的编辑距离"""
    if not a or not b:
        return max(len(a), len(b))

    matrix = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]

    for i in range(len(a) + 1):
        matrix[i][0] = i
    for j in range(len(b) + 1):
        matrix[0][j] = j

    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            matrix[i][j] = min(
                matrix[i - 1][j] + 1,
                matrix[i][j - 1] + 1,
                matrix[i - 1][j - 1] + cost,
            )

    return matrix[len(a)][len(b)]


# ============================================================
# 9 种匹配策略
# ============================================================

def simple_replacer(content: str, find: str) -> Generator[str, None, None]:
    """策略1: 精确匹配"""
    yield find


def line_trimmed_replacer(content: str, find: str) -> Generator[str, None, None]:
    """策略2: 行首尾空格 trimmed 匹配"""
    original_lines = content.split("\n")
    search_lines = find.split("\n")

    # 移除末尾空行
    if search_lines and search_lines[-1] == "":
        search_lines.pop()

    for i in range(len(original_lines) - len(search_lines) + 1):
        matches = True
        for j in range(len(search_lines)):
            if original_lines[i + j].strip() != search_lines[j].strip():
                matches = False
                break

        if matches:
            match_start = sum(len(original_lines[k]) + 1 for k in range(i))
            match_end = match_start
            for k in range(len(search_lines)):
                match_end += len(original_lines[i + k])
                if k < len(search_lines) - 1:
                    match_end += 1  # 换行符
            yield content[match_start:match_end]


# 相似度阈值
SINGLE_CANDIDATE_SIMILARITY_THRESHOLD = 0.65
MULTIPLE_CANDIDATES_SIMILARITY_THRESHOLD = 0.65


def block_anchor_replacer(content: str, find: str) -> Generator[str, None, None]:
    """策略3: 使用首尾行作为锚点，中间行用 Levenshtein 相似度匹配"""
    original_lines = content.split("\n")
    search_lines = find.split("\n")

    if len(search_lines) < 3:
        return

    if search_lines and search_lines[-1] == "":
        search_lines.pop()

    first_line_search = search_lines[0].strip()
    last_line_search = search_lines[-1].strip()
    search_block_size = len(search_lines)
    max_line_delta = max(1, search_block_size // 4)

    # 收集所有候选位置
    candidates = []
    for i in range(len(original_lines)):
        if original_lines[i].strip() != first_line_search:
            continue

        for j in range(i + 2, len(original_lines)):
            if original_lines[j].strip() == last_line_search:
                actual_block_size = j - i + 1
                if abs(actual_block_size - search_block_size) <= max_line_delta:
                    candidates.append((i, j))
                break

    if not candidates:
        return

    # 单候选场景
    if len(candidates) == 1:
        start_line, end_line = candidates[0]
        actual_block_size = end_line - start_line + 1
        lines_to_check = min(search_block_size - 2, actual_block_size - 2)

        similarity = 0.0
        if lines_to_check > 0:
            for j in range(1, min(search_block_size - 1, actual_block_size - 1)):
                orig_line = original_lines[start_line + j].strip()
                search_line = search_lines[j].strip()
                max_len = max(len(orig_line), len(search_line))
                if max_len == 0:
                    continue
                distance = levenshtein(orig_line, search_line)
                similarity += (1 - distance / max_len) / lines_to_check
                if similarity >= SINGLE_CANDIDATE_SIMILARITY_THRESHOLD:
                    break
        else:
            similarity = 1.0

        if similarity >= SINGLE_CANDIDATE_SIMILARITY_THRESHOLD:
            match_start = sum(len(original_lines[k]) + 1 for k in range(start_line))
            match_end = match_start
            for k in range(start_line, end_line + 1):
                match_end += len(original_lines[k])
                if k < end_line:
                    match_end += 1
            yield content[match_start:match_end]
        return

    # 多候选场景
    best_match = None
    max_similarity = -1.0

    for start_line, end_line in candidates:
        actual_block_size = end_line - start_line + 1
        lines_to_check = min(search_block_size - 2, actual_block_size - 2)

        similarity = 0.0
        if lines_to_check > 0:
            for j in range(1, min(search_block_size - 1, actual_block_size - 1)):
                orig_line = original_lines[start_line + j].strip()
                search_line = search_lines[j].strip()
                max_len = max(len(orig_line), len(search_line))
                if max_len == 0:
                    continue
                distance = levenshtein(orig_line, search_line)
                similarity += 1 - distance / max_len
            similarity /= lines_to_check
        else:
            similarity = 1.0

        if similarity > max_similarity:
            max_similarity = similarity
            best_match = (start_line, end_line)

    if max_similarity >= MULTIPLE_CANDIDATES_SIMILARITY_THRESHOLD and best_match:
        start_line, end_line = best_match
        match_start = sum(len(original_lines[k]) + 1 for k in range(start_line))
        match_end = match_start
        for k in range(start_line, end_line + 1):
            match_end += len(original_lines[k])
            if k < end_line:
                match_end += 1
        yield content[match_start:match_end]


def whitespace_normalized_replacer(content: str, find: str) -> Generator[str, None, None]:
    """策略4: 空白字符归一化匹配"""
    def normalize_ws(text: str) -> str:
        return re.sub(r'\s+', ' ', text).strip()

    normalized_find = normalize_ws(find)

    # 单行匹配
    lines = content.split("\n")
    for i, line in enumerate(lines):
        if normalize_ws(line) == normalized_find:
            yield line
        else:
            # 检查子串匹配
            normalized_line = normalize_ws(line)
            if normalized_find in normalized_line:
                words = find.strip().split()
                if words:
                    pattern = r'\s+'.join(re.escape(w) for w in words)
                    try:
                        match = re.search(pattern, line)
                        if match:
                            yield match.group()
                    except re.error:
                        pass

    # 多行匹配
    find_lines = find.split("\n")
    if len(find_lines) > 1:
        for i in range(len(lines) - len(find_lines) + 1):
            block = "\n".join(lines[i:i + len(find_lines)])
            if normalize_ws(block) == normalized_find:
                yield block


def indentation_flexible_replacer(content: str, find: str) -> Generator[str, None, None]:
    """策略5: 缩进灵活匹配"""
    def remove_indentation(text: str) -> str:
        lines = text.split("\n")
        non_empty = [l for l in lines if l.strip()]
        if not non_empty:
            return text
        min_indent = min(len(l) - len(l.lstrip()) for l in non_empty)
        return "\n".join(
            l[min_indent:] if l.strip() else l for l in lines
        )

    normalized_find = remove_indentation(find)
    content_lines = content.split("\n")
    find_lines = find.split("\n")

    for i in range(len(content_lines) - len(find_lines) + 1):
        block = "\n".join(content_lines[i:i + len(find_lines)])
        if remove_indentation(block) == normalized_find:
            yield block


def escape_normalized_replacer(content: str, find: str) -> Generator[str, None, None]:
    """策略6: 转义字符归一化匹配"""
    def unescape(s: str) -> str:
        replacements = {
            "\\n": "\n", "\\t": "\t", "\\": "\\",
            "\\'": "'", '\\"': '"', "\\`": "`",
            "\\\n": "\n", "\\$": "$",
        }
        for old, new in replacements.items():
            s = s.replace(old, new)
        return s

    unescaped_find = unescape(find)

    # 直接匹配
    if unescaped_find in content:
        yield unescaped_find

    # 逐块匹配
    lines = content.split("\n")
    find_lines = unescaped_find.split("\n")

    for i in range(len(lines) - len(find_lines) + 1):
        block = "\n".join(lines[i:i + len(find_lines)])
        if unescape(block) == unescaped_find:
            yield block


def trimmed_boundary_replacer(content: str, find: str) -> Generator[str, None, None]:
    """策略7: 边界 trimmed 匹配"""
    trimmed_find = find.strip()

    if trimmed_find == find:
        return

    # 直接查找
    if trimmed_find in content:
        yield trimmed_find

    # 块匹配
    lines = content.split("\n")
    find_lines = find.split("\n")

    for i in range(len(lines) - len(find_lines) + 1):
        block = "\n".join(lines[i:i + len(find_lines)])
        if block.strip() == trimmed_find:
            yield block


def context_aware_replacer(content: str, find: str) -> Generator[str, None, None]:
    """策略8: 上下文感知匹配（首尾行锚点 + 50% 行匹配）"""
    find_lines = find.split("\n")
    if len(find_lines) < 3:
        return

    if find_lines and find_lines[-1] == "":
        find_lines.pop()

    content_lines = content.split("\n")
    first_line = find_lines[0].strip()
    last_line = find_lines[-1].strip()

    for i in range(len(content_lines)):
        if content_lines[i].strip() != first_line:
            continue

        for j in range(i + 2, len(content_lines)):
            if content_lines[j].strip() == last_line:
                block_lines = content_lines[i:j + 1]

                if len(block_lines) == len(find_lines):
                    matching = 0
                    total = 0
                    for k in range(1, len(block_lines) - 1):
                        block_line = block_lines[k].strip()
                        find_line = find_lines[k].strip()
                        if block_line or find_line:
                            total += 1
                            if block_line == find_line:
                                matching += 1

                    if total == 0 or matching / total >= 0.5:
                        yield "\n".join(block_lines)
                        break
                break


def multi_occurrence_replacer(content: str, find: str) -> Generator[str, None, None]:
    """策略9: 多次出现匹配（配合 replace_all 使用）"""
    start = 0
    while True:
        idx = content.find(find, start)
        if idx == -1:
            break
        yield find
        start = idx + len(find)


# 标点归一化映射（弯引号→直引号，纯 1:1，无长度变化风险）
_PUNCT_MAP = str.maketrans({
    "\u201c": '"', "\u201d": '"',   # 弯双引号
    "\u2018": "'", "\u2019": "'",   # 弯单引号
})


def unicode_normalized_replacer(content: str, find: str) -> Generator[str, None, None]:
    """策略10: 标点归一化匹配（弯引号→直引号等）"""
    norm_find = find.translate(_PUNCT_MAP)
    norm_content = content.translate(_PUNCT_MAP)
    idx = norm_content.find(norm_find)
    if idx != -1:
        yield content[idx:idx + len(find)]


# ============================================================
# 策略执行链
# ============================================================

ALL_REPLACERS: list[Replacer] = [
    simple_replacer,
    line_trimmed_replacer,
    block_anchor_replacer,
    whitespace_normalized_replacer,
    indentation_flexible_replacer,
    escape_normalized_replacer,
    trimmed_boundary_replacer,
    context_aware_replacer,
    multi_occurrence_replacer,
    unicode_normalized_replacer,
]


def is_disproportionate_match(search: str, old_string: str) -> bool:
    """检测匹配块是否过大（防止误匹配）"""
    old_lines = old_string.count("\n") + 1
    search_lines = search.count("\n") + 1

    if search_lines >= max(old_lines + 3, old_lines * 2):
        return True
    if old_lines == 1:
        return False
    return len(search.strip()) > max(len(old_string.strip()) + 500, len(old_string.strip()) * 4)


# ============================================================
# 核心替换函数
# ============================================================

@dataclass
class EditResult:
    success: bool
    message: str
    diff: str = ""
    replacements: int = 0


def replace(
    content: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
) -> str:
    """
    执行文本替换，依次尝试 9 种匹配策略。

    Raises:
        ValueError: 找不到匹配或匹配不唯一
    """
    if old_string == new_string:
        raise ValueError("No changes to apply: old_string and new_string are identical.")
    if old_string == "":
        raise ValueError("old_string cannot be empty. Use write_file to create or overwrite a file.")

    not_found = True

    for replacer in ALL_REPLACERS:
        for search in replacer(content, old_string):
            idx = content.find(search)
            if idx == -1:
                continue
            not_found = False

            if is_disproportionate_match(search, old_string):
                raise ValueError(
                    "Refusing replacement because the matched span is much larger than old_string. "
                    "Re-read the file and provide the full exact old_string for the intended replacement."
                )

            if replace_all:
                return content.replace(search, new_string)

            last_idx = content.rfind(search)
            if idx != last_idx:
                continue  # 多个匹配，跳过

            return content[:idx] + new_string + content[idx + len(search):]

    if not_found:
        raise ValueError(
            "Could not find old_string in the file. "
            "It must match exactly, including whitespace, indentation, and line endings."
        )
    raise ValueError(
        "Found multiple matches for old_string. "
        "Provide more surrounding context to make the match unique."
    )


def generate_diff(file_path: str, old_content: str, new_content: str) -> str:
    """生成 unified diff"""
    old_lines = normalize_line_endings(old_content).splitlines(keepends=True)
    new_lines = normalize_line_endings(new_content).splitlines(keepends=True)

    import difflib
    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"a/{file_path}",
        tofile=f"b/{file_path}",
        n=3,
    )
    return "".join(diff)


# ============================================================
# edit_file 工具入口
# ============================================================

def edit_file(
    path: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
    workdir: str = None,
) -> str:
    """
    编辑文件工具入口（带文件级写锁）。

    同一文件的并发写操作会串行化，写操作排斥所有 reader，不同文件可以并行。
    """
    manager = get_file_lock_manager()
    return manager.run_write_locked(
        path, _edit_file_impl, path, old_string, new_string, replace_all, workdir
    )


def _edit_file_impl(
    path: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
    workdir: str = None,
) -> str:
    """
    编辑文件实际实现（无锁，由 edit_file 调用）。

    Args:
        path: 文件路径（相对或绝对）
        old_string: 要替换的文本
        new_string: 替换后的文本
        replace_all: 是否替换所有匹配项
        workdir: 工作目录

    Returns:
        操作结果消息
    """
    try:
        # 解析路径
        if workdir is None:
            workdir = os.getcwd()

        file_path = Path(path)
        if not file_path.is_absolute():
            file_path = Path(workdir) / file_path

        file_path = file_path.resolve()

        # 检查文件是否存在
        if not file_path.exists():
            return f"Error: File not found: {path}"
        if file_path.is_dir():
            return f"Error: Path is a directory, not a file: {path}"

        # 读取文件（处理 BOM）
        source = read_file_with_bom(file_path)
        content_old = source.text

        # 检测行尾符并统一转换
        ending = detect_line_ending(content_old)
        old_normalized = convert_line_ending(old_string, ending)
        new_normalized = convert_line_ending(new_string, ending)

        # 执行替换
        try:
            content_new = replace(content_old, old_normalized, new_normalized, replace_all)
        except ValueError as e:
            return f"Error: {e}"

        # 处理 BOM
        result = split_bom(content_new)
        desired_bom = source.bom or result.bom
        final_content = join_bom(result.text, desired_bom)

        # 写入文件
        file_path.write_text(final_content, encoding="utf-8")

        # 计算替换次数
        if replace_all:
            count = content_old.count(old_normalized)
        else:
            count = 1

        # 生成 diff
        diff = generate_diff(path, content_old, content_new)

        return f"Edited {path} ({count} replacement{'s' if count > 1 else ''})\n{diff}"

    except Exception as e:
        return f"Error: {e}"


# ============================================================
# 工具定义（用于注册到 agent）
# ============================================================

EDIT_FILE_TOOL_DEF = {
    "name": "edit_file",
    "description": (
        "Performs exact string replacements in files.\n\n"
        "Usage:\n"
        "- old_string must match exactly (including whitespace and indentation).\n"
        "- Supports fuzzy matching: line-trimmed, block-anchor, whitespace-normalized, etc.\n"
        "- If old_string is found multiple times, provide more context or use replace_all=true.\n"
        "- old_string cannot be empty; use write_file to create or overwrite a file."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "The path to the file to modify",
            },
            "old_string": {
                "type": "string",
                "description": "The text to replace (must be unique in the file unless replace_all=true)",
            },
            "new_string": {
                "type": "string",
                "description": "The text to replace it with (must be different from old_string)",
            },
            "replace_all": {
                "type": "boolean",
                "description": "Replace all occurrences of old_string (default false)",
                "default": False,
            },
        },
        "required": ["path", "old_string", "new_string"],
    },
}


# ============================================================
# 测试
# ============================================================

if __name__ == "__main__":
    # 简单测试
    test_content = """\
def hello():
    print("hello world")
    return 1

def goodbye():
    print("goodbye world")
    return 2
"""

    # 测试1: 精确匹配
    result = replace(test_content, 'print("hello world")', 'print("hello!")')
    assert 'print("hello!")' in result
    print("[OK] Test 1 passed: simple match")

    # 测试2: 行 trimmed 匹配
    result = replace(
        test_content,
        'print("hello world")',  # 无缩进
        'print("hi")',
    )
    assert 'print("hi")' in result
    print("[OK] Test 2 passed: line trimmed match")

    # 测试3: 块锚点匹配 - 首尾行相同，中间行略有不同
    result = replace(
        test_content,
        'def hello():\n    print("hello wrold")\n    return 1',  # typo "wrold"
        'def hello():\n    print("hello!")\n    return 99',
    )
    assert 'return 99' in result
    print("[OK] Test 3 passed: block anchor match")

    # 测试4: 缩进灵活匹配
    result = replace(
        test_content,
        'def hello():\nprint("hello world")\nreturn 1',  # 无缩进
        'def hello():\n    print("hi")\n    return 99',
    )
    assert 'return 99' in result
    print("[OK] Test 4 passed: indentation flexible match")

    print("\nAll tests passed!")
