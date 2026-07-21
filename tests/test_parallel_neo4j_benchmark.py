"""
真实 Neo4j 并行 vs 串行查询耗时对比测试

连接真实 Neo4j 数据库，对比串行和并行执行 cypher 查询的时间差异。
"""

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# 加载 .env
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from my_novel_agent.novel_graph import NovelGraphStore


# ============================================================
# 测试查询（模拟真实场景：模型一次返回多个 cypher 查询）
# ============================================================

QUERIES = [
    # 查询 1: 获取所有角色
    {"cypher": "MATCH (n:GraphNode {project_id: $project_id, kind: 'Character'}) RETURN n.id, n.name LIMIT 10", "params": {}},
    # 查询 2: 获取所有章节
    {"cypher": "MATCH (n:GraphNode {project_id: $project_id, kind: 'Chapter'}) RETURN n.id, n.name ORDER BY n.id LIMIT 10", "params": {}},
    # 查询 3: 获取所有事件
    {"cypher": "MATCH (n:GraphNode {project_id: $project_id, kind: 'Event'}) RETURN n.id, n.name LIMIT 10", "params": {}},
    # 查询 4: 获取角色关系
    {"cypher": "MATCH (a:GraphNode {project_id: $project_id})-[r]->(b:GraphNode {project_id: $project_id}) RETURN a.name, type(r), b.name LIMIT 10", "params": {}},
    # 查询 5: 获取场景
    {"cypher": "MATCH (n:GraphNode {project_id: $project_id, kind: 'Scene'}) RETURN n.id, n.name LIMIT 10", "params": {}},
    # 查询 6: 统计各类节点数量
    {"cypher": "MATCH (n:GraphNode {project_id: $project_id}) RETURN n.kind, count(*) AS cnt ORDER BY cnt DESC", "params": {}},
    # 查询 7: 获取时间线
    {"cypher": "MATCH (n:GraphNode {project_id: $project_id, kind: 'TimePoint'}) RETURN n.id, n.name ORDER BY n.global_order LIMIT 10", "params": {}},
    # 查询 8: 获取状态
    {"cypher": "MATCH (n:GraphNode {project_id: $project_id, kind: 'State'}) RETURN n.id, n.name LIMIT 10", "params": {}},
]


# ============================================================
# 执行函数
# ============================================================

def execute_single_cypher(store: NovelGraphStore, cypher: str, params: dict, limit: int = None) -> str:
    """执行单个 cypher 查询。"""
    return json.dumps(store.read_cypher(cypher=cypher, params=params, limit=limit), ensure_ascii=False, indent=2)


def execute_sequential(store: NovelGraphStore, queries: list[dict]) -> list[dict]:
    """串行执行所有查询。"""
    results = []
    for q in queries:
        try:
            output = execute_single_cypher(store, q["cypher"], q.get("params", {}))
            results.append({"ok": True, "output": output})
        except Exception as e:
            results.append({"ok": False, "error": str(e)})
    return results


def _execute_one_shared(store: NovelGraphStore, cypher: str, params: dict, index: int) -> tuple[int, dict]:
    """在线程池中执行单个查询。共享同一个 store（driver 内置连接池）。"""
    try:
        output = execute_single_cypher(store, cypher, params)
        return index, {"ok": True, "output": output}
    except Exception as e:
        return index, {"ok": False, "error": str(e)}


def execute_parallel(store: NovelGraphStore, queries: list[dict], max_workers: int = 4) -> list[dict]:
    """并行执行所有查询（共享 driver，Neo4j driver 线程安全，内置连接池）。"""
    if len(queries) <= 1:
        return execute_sequential(store, queries)

    results_by_index = {}
    with ThreadPoolExecutor(max_workers=min(len(queries), max_workers)) as executor:
        futures = {
            executor.submit(_execute_one_shared, store, q["cypher"], q.get("params", {}), i): i
            for i, q in enumerate(queries)
        }
        for future in as_completed(futures):
            index, result = future.result()
            results_by_index[index] = result

    return [results_by_index[i] for i in range(len(queries))]


# ============================================================
# 基准测试
# ============================================================

def run_benchmark(name: str, queries: list[dict], runs: int = 3):
    """运行基准测试。"""
    print(f"\n{'='*60}")
    print(f"场景: {name}")
    print(f"查询数量: {len(queries)}")
    print(f"运行次数: {runs}")
    print(f"{'='*60}")

    # 验证连接
    store = NovelGraphStore.from_env()
    project_id = store.project_id
    print(f"Project ID: {project_id}")

    # 注入 project_id 到 params
    for q in queries:
        q.setdefault("params", {})["project_id"] = project_id

    # 串行测试
    seq_times = []
    for i in range(runs):
        start = time.perf_counter()
        seq_results = execute_sequential(store, queries)
        elapsed = time.perf_counter() - start
        seq_times.append(elapsed)
        ok_count = sum(1 for r in seq_results if r["ok"])
        print(f"  串行 第{i+1}次: {elapsed*1000:.0f}ms ({ok_count}/{len(queries)} 成功)")

    # 并行测试（共享同一个 store/driver，driver 内置连接池）
    par_times = []
    for i in range(runs):
        start = time.perf_counter()
        par_results = execute_parallel(store, queries)
        elapsed = time.perf_counter() - start
        par_times.append(elapsed)
        ok_count = sum(1 for r in par_results if r["ok"])
        print(f"  并行 第{i+1}次: {elapsed*1000:.0f}ms ({ok_count}/{len(queries)} 成功)")

    store.close()

    seq_avg = sum(seq_times) / len(seq_times)
    par_avg = sum(par_times) / len(par_times)
    speedup = seq_avg / par_avg if par_avg > 0 else float("inf")

    print(f"\n串行平均: {seq_avg*1000:.0f}ms")
    print(f"并行平均: {par_avg*1000:.0f}ms")
    print(f"加速比: {speedup:.2f}x")
    print(f"节省: {(seq_avg - par_avg)*1000:.0f}ms ({(1 - par_avg/seq_avg)*100:.1f}%)")

    return {"name": name, "queries": len(queries), "seq_ms": seq_avg*1000, "par_ms": par_avg*1000, "speedup": speedup}


# ============================================================
# 主入口
# ============================================================

def main():
    print("Neo4j 并行 vs 串行查询基准测试")
    print(f"NEO4J_URI: {os.getenv('NEO4J_URI', '(未设置)')}")

    results = []

    # 测试 1: 3 个查询
    results.append(run_benchmark("3 个 cypher 查询", QUERIES[:3]))

    # 测试 2: 5 个查询
    results.append(run_benchmark("5 个 cypher 查询", QUERIES[:5]))

    # 测试 3: 8 个查询
    results.append(run_benchmark("8 个 cypher 查询", QUERIES[:8]))

    # 汇总
    print(f"\n{'='*70}")
    print("汇总报告")
    print(f"{'='*70}")
    print(f"{'场景':<25} {'查询数':>6} {'串行(ms)':>10} {'并行(ms)':>10} {'加速比':>8}")
    print("-"*70)
    for r in results:
        print(f"{r['name']:<25} {r['queries']:>6} {r['seq_ms']:>10.0f} {r['par_ms']:>10.0f} {r['speedup']:>7.2f}x")
    print(f"{'='*70}")


if __name__ == "__main__":
    main()
