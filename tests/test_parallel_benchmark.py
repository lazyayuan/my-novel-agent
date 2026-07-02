"""
并行 vs 串行工具执行耗时对比测试

模拟真实场景：模型一次返回多个 tool_use（如多个 cypher 查询），
对比串行执行和并行执行的时间差异。
"""

import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from unittest.mock import MagicMock


# ============================================================
# 模拟工具执行（带真实 I/O 延迟）
# ============================================================

def simulate_cypher_query(query_name: str, delay_ms: int = 100) -> str:
    """模拟一次 cypher 查询，包含网络延迟和数据库查询时间。"""
    time.sleep(delay_ms / 1000.0)
    return f"Result for {query_name}: [{', '.join(f'node_{i}' for i in range(3))}]"


def simulate_read_file(path: str, delay_ms: int = 50) -> str:
    """模拟一次文件读取。"""
    time.sleep(delay_ms / 1000.0)
    return f"Content of {path}"


def simulate_bash_command(command: str, delay_ms: int = 80) -> str:
    """模拟一次 bash 命令执行。"""
    time.sleep(delay_ms / 1000.0)
    return f"Output of: {command}"


# ============================================================
# 模拟 tool_use block
# ============================================================

class FakeToolBlock:
    def __init__(self, block_id: str, name: str, input: dict):
        self.id = block_id
        self.type = "tool_use"
        self.name = name
        self.input = input


def make_cypher_blocks(n: int) -> list[FakeToolBlock]:
    """生成 n 个 cypher 查询的 tool_use blocks。"""
    queries = [
        "MATCH (c:Character {name: $name})-[:APPEARS_IN]->(ch:Chapter) RETURN ch",
        "MATCH (c:Character)-[:RELATES_TO {type: $rel_type}]->(other:Character) RETURN c, other",
        "MATCH (ch:Chapter {id: $chapter_id})-[:CONTAINS]->(s:Scene) RETURN s ORDER BY s.index",
        "MATCH (e:Event {chapter_id: $ch_id})-[:INVOLVES]->(c:Character) RETURN e, c",
        "MATCH (c:Character) WHERE c.name CONTAINS $keyword RETURN c.name, c.role",
        "MATCH (ch:Chapter) WHERE ch.title CONTAINS $keyword RETURN ch.id, ch.title",
        "MATCH (c:Character)-[:LOCATED_AT]->(l:Location) WHERE l.name = $loc RETURN c",
        "MATCH path = (c1:Character {name: $n1})-[*1..3]-(c2:Character {name: $n2}) RETURN path",
    ]
    return [
        FakeToolBlock(
            block_id=f"block_{i}",
            name="graph_read_cypher",
            input={"cypher": queries[i % len(queries)], "params": {"name": "主角"}, "limit": 10},
        )
        for i in range(n)
    ]


def make_mixed_blocks() -> list[FakeToolBlock]:
    """生成混合类型的 tool_use blocks（cypher + read_file + bash）。"""
    return [
        FakeToolBlock("b0", "graph_read_cypher", {"cypher": "MATCH (c:Character) RETURN c", "params": {}, "limit": 10}),
        FakeToolBlock("b1", "read_file", {"path": "chapters/ch01.md"}),
        FakeToolBlock("b2", "graph_read_cypher", {"cypher": "MATCH (ch:Chapter) RETURN ch", "params": {}, "limit": 10}),
        FakeToolBlock("b3", "bash", {"command": "wc -l chapters/*.md"}),
        FakeToolBlock("b4", "graph_read_cypher", {"cypher": "MATCH (e:Event) RETURN e", "params": {}, "limit": 10}),
    ]


# ============================================================
# 模拟工具处理器
# ============================================================

TOOL_HANDLERS = {
    "graph_read_cypher": lambda cypher, params=None, limit=None: simulate_cypher_query(cypher, delay_ms=120),
    "read_file": lambda path, limit=None, start_line=None: simulate_read_file(path, delay_ms=60),
    "bash": lambda command: simulate_bash_command(command, delay_ms=90),
}


# ============================================================
# 串行执行（原有逻辑）
# ============================================================

def execute_sequential(tool_blocks: list[FakeToolBlock]) -> list[dict]:
    """串行执行工具调用。"""
    results = []
    for b in tool_blocks:
        handler = TOOL_HANDLERS.get(b.name, lambda **kw: "Unknown tool")
        try:
            output = str(handler(**b.input))
            results.append({"tool_use_id": b.id, "content": output})
        except Exception as exc:
            results.append({"tool_use_id": b.id, "content": str(exc), "is_error": True})
    return results


# ============================================================
# 并行执行（新逻辑）
# ============================================================

def _execute_single(block: FakeToolBlock) -> tuple[str, dict, Exception | None]:
    """执行单个工具，返回 (block_id, result_dict, exception)。"""
    handler = TOOL_HANDLERS.get(block.name, lambda **kw: "Unknown tool")
    try:
        output = str(handler(**block.input))
        return block.id, {"tool_use_id": block.id, "content": output}, None
    except Exception as exc:
        return block.id, {"tool_use_id": block.id, "content": str(exc), "is_error": True}, exc


def execute_parallel(tool_blocks: list[FakeToolBlock], max_workers: int = 4) -> list[dict]:
    """并行执行工具调用。"""
    if len(tool_blocks) <= 1:
        return execute_sequential(tool_blocks)

    results_by_id = {}
    with ThreadPoolExecutor(max_workers=min(len(tool_blocks), max_workers)) as executor:
        futures = {executor.submit(_execute_single, b): b for b in tool_blocks}
        for future in as_completed(futures):
            block_id, result, _ = future.result()
            results_by_id[block_id] = result

    return [results_by_id[b.id] for b in tool_blocks]


# ============================================================
# 测试
# ============================================================

def benchmark_sequential_vs_parallel(name: str, tool_blocks: list[FakeToolBlock], runs: int = 3):
    """运行基准测试并打印结果。"""
    print(f"\n{'='*60}")
    print(f"场景: {name}")
    print(f"工具数量: {len(tool_blocks)}")
    print(f"运行次数: {runs}")
    print(f"{'='*60}")

    # 预热
    execute_sequential(tool_blocks[:1])
    execute_parallel(tool_blocks[:1])

    # 串行
    seq_times = []
    for _ in range(runs):
        start = time.perf_counter()
        seq_results = execute_sequential(tool_blocks)
        elapsed = time.perf_counter() - start
        seq_times.append(elapsed)

    # 并行
    par_times = []
    for _ in range(runs):
        start = time.perf_counter()
        par_results = execute_parallel(tool_blocks)
        elapsed = time.perf_counter() - start
        par_times.append(elapsed)

    seq_avg = sum(seq_times) / len(seq_times)
    par_avg = sum(par_times) / len(par_times)
    speedup = seq_avg / par_avg if par_avg > 0 else float("inf")

    print(f"\n串行平均耗时: {seq_avg*1000:.1f} ms")
    print(f"并行平均耗时: {par_avg*1000:.1f} ms")
    print(f"加速比: {speedup:.2f}x")
    print(f"节省时间: {(seq_avg - par_avg)*1000:.1f} ms ({(1 - par_avg/seq_avg)*100:.1f}%)")

    # 验证结果一致性
    assert len(seq_results) == len(par_results), "结果数量不一致"
    seq_ids = {r["tool_use_id"] for r in seq_results}
    par_ids = {r["tool_use_id"] for r in par_results}
    assert seq_ids == par_ids, "结果 ID 不一致"

    return {"name": name, "blocks": len(tool_blocks), "seq_ms": seq_avg*1000, "par_ms": par_avg*1000, "speedup": speedup}


def test_benchmark_cypher_3():
    """3 个 cypher 查询并行 vs 串行"""
    blocks = make_cypher_blocks(3)
    result = benchmark_sequential_vs_parallel("3 个 cypher 查询", blocks)
    assert result["speedup"] > 1.5, f"3 个 cypher 并行应至少快 1.5x，实际 {result['speedup']:.2f}x"
    print("[OK] test_benchmark_cypher_3")


def test_benchmark_cypher_5():
    """5 个 cypher 查询并行 vs 串行"""
    blocks = make_cypher_blocks(5)
    result = benchmark_sequential_vs_parallel("5 个 cypher 查询", blocks)
    assert result["speedup"] > 2.0, f"5 个 cypher 并行应至少快 2x，实际 {result['speedup']:.2f}x"
    print("[OK] test_benchmark_cypher_5")


def test_benchmark_cypher_8():
    """8 个 cypher 查询并行 vs 串行"""
    blocks = make_cypher_blocks(8)
    result = benchmark_sequential_vs_parallel("8 个 cypher 查询", blocks)
    assert result["speedup"] > 3.0, f"8 个 cypher 并行应至少快 3x，实际 {result['speedup']:.2f}x"
    print("[OK] test_benchmark_cypher_8")


def test_benchmark_mixed_tools():
    """混合工具（cypher + read_file + bash）并行 vs 串行"""
    blocks = make_mixed_blocks()
    result = benchmark_sequential_vs_parallel("混合工具 (cypher + read_file + bash)", blocks)
    assert result["speedup"] > 2.0, f"混合工具并行应至少快 2x，实际 {result['speedup']:.2f}x"
    print("[OK] test_benchmark_mixed_tools")


def test_benchmark_single_tool_no_overhead():
    """单个工具不应有线程开销"""
    blocks = make_cypher_blocks(1)

    seq_times = []
    for _ in range(5):
        start = time.perf_counter()
        execute_sequential(blocks)
        seq_times.append(time.perf_counter() - start)

    par_times = []
    for _ in range(5):
        start = time.perf_counter()
        execute_parallel(blocks)
        par_times.append(time.perf_counter() - start)

    seq_avg = sum(seq_times) / len(seq_times)
    par_avg = sum(par_times) / len(par_times)
    overhead = abs(par_avg - seq_avg) / seq_avg * 100

    print(f"\n单个工具 - 串行: {seq_avg*1000:.1f}ms, 并行: {par_avg*1000:.1f}ms, 开销: {overhead:.1f}%")
    assert overhead < 20, f"单个工具并行开销应 < 20%，实际 {overhead:.1f}%"
    print("[OK] test_benchmark_single_tool_no_overhead")


# ============================================================
# 汇总报告
# ============================================================

def print_summary(results: list[dict]):
    print("\n" + "="*70)
    print("汇总报告")
    print("="*70)
    print(f"{'场景':<35} {'工具数':>6} {'串行(ms)':>10} {'并行(ms)':>10} {'加速比':>8}")
    print("-"*70)
    for r in results:
        print(f"{r['name']:<35} {r['blocks']:>6} {r['seq_ms']:>10.1f} {r['par_ms']:>10.1f} {r['speedup']:>7.2f}x")
    print("="*70)


if __name__ == "__main__":
    results = []

    blocks3 = make_cypher_blocks(3)
    results.append(benchmark_sequential_vs_parallel("3 个 cypher 查询", blocks3))

    blocks5 = make_cypher_blocks(5)
    results.append(benchmark_sequential_vs_parallel("5 个 cypher 查询", blocks5))

    blocks8 = make_cypher_blocks(8)
    results.append(benchmark_sequential_vs_parallel("8 个 cypher 查询", blocks8))

    mixed = make_mixed_blocks()
    results.append(benchmark_sequential_vs_parallel("混合工具", mixed))

    print_summary(results)
    print("\nAll benchmarks completed!")
