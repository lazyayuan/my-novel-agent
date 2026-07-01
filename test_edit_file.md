1. SimpleReplacer — 精确匹配
edit.ts:244-246

最简单的策略，直接原样匹配。


文件内容: "hello world"
oldString: "hello world"
匹配结果: ✅ 精确匹配
场景：LLM 输出的文本和文件内容完全一致。

2. LineTrimmedReplacer — 行首尾空格 trimmed 匹配
edit.ts:248-286

每行首尾空格被忽略后再匹配。


文件内容: "  hello world  "
oldString: "hello world"
匹配结果: ✅ trimmed 后匹配
场景：LLM 忽略了行首尾的空格。

3. BlockAnchorReplacer — 首尾行锚点匹配
edit.ts:288-425

用第一行和最后一行作为锚点，中间行用 Levenshtein 编辑距离 计算相似度。


文件内容:          oldString:
function hello()   function hello()
  return 1         return 2       ← 中间行不同
}                  }

匹配结果: ✅ 首尾行相同，中间行相似度 > 0.65
场景：LLM 修改了代码中间部分，首尾行没变。

4. WhitespaceNormalizedReplacer — 空白字符归一化
edit.ts:427-469

将连续空白（空格、tab）归一化为单个空格。


文件内容: "hello    world"   （多个空格）
oldString: "hello world"     （单个空格）
匹配结果: ✅ 归一化后匹配
场景：LLM 输出的空格数量和文件不一致。

5. IndentationFlexibleReplacer — 缩进灵活匹配
edit.ts:471-497

移除公共缩进后再比较。


文件内容:              oldString:
    function hello()   function hello()   ← 移除 4 空格缩进
      return 1         return 1
    }                  }

匹配结果: ✅ 去掉缩进后匹配
场景：LLM 忽略了代码块的整体缩进层级。

6. EscapeNormalizedReplacer — 转义字符归一化
edit.ts:499-546

处理转义字符（\n、\t、\' 等）。


文件内容: "hello\nworld"        （实际换行）
oldString: "hello\\nworld"      （字面 \n）
匹配结果: ✅ 反转义后匹配
场景：LLM 把实际换行写成了 \n 字面量。

7. TrimmedBoundaryReplacer — 边界 trimmed 匹配
edit.ts:562-586

整个文本首尾空白被忽略。


文件内容: "  hello world\n"   （首尾有空白）
oldString: "hello world"      （无空白）
匹配结果: ✅ trimmed 后匹配
场景：LLM 忽略了整个文本块首尾的空白。

8. ContextAwareReplacer — 上下文感知匹配
edit.ts:588-644

要求至少 3 行，用首尾行作锚点，中间行 50% 以上匹配 即可。


文件内容:              oldString:
function hello()       function hello()
  const x = 1          const y = 2      ← 不同
  return x             return y         ← 不同
}                      }

匹配结果: ✅ 首尾行相同，中间 2 行有 1 行匹配 = 50%
场景：LLM 修改了多行代码，但保留了函数签名和闭合括号。

9. MultiOccurrenceReplacer — 多次出现匹配
edit.ts:548-560

找出所有精确匹配的位置。


文件内容: "hello world, hello everyone"
oldString: "hello"

匹配结果: ✅ 找到 2 个位置
配合 replaceAll: true → 全部替换
场景：批量重命名变量。