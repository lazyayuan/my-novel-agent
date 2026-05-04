import os
from neo4j import GraphDatabase
from dotenv import load_dotenv
from novel_graph import NovelGraphStore

class GraphConnectionTester:
    """测试Neo4j图数据库连接的类"""
    
    def __init__(self):
        # 确保加载 .env 文件中的环境变量
        load_dotenv()
        
    def test_connection_via_driver(self):
        """直接使用 neo4j driver 测试连接并获取数据库版本"""
        uri = os.getenv("NEO4J_URI", "bolt://127.0.0.1:7687")
        username = os.getenv("NEO4J_USERNAME", "neo4j")
        password = os.getenv("NEO4J_PASSWORD")
        
        if not password:
            print("❌ 错误: 环境中缺少 NEO4J_PASSWORD 变量，请检查 .env 文件。")
            return False

        print(f"尝试连接到 Neo4j: {uri} (用户: {username})")
        
        try:
            with GraphDatabase.driver(uri, auth=(username, password)) as driver:
                driver.verify_connectivity()
                print("✅ 成功连接到 Neo4j 数据库！")
                
                # 获取数据库信息
                with driver.session() as session:
                    result = session.run("CALL dbms.components() YIELD name, versions, edition UNWIND versions AS version RETURN name, version, edition")
                    for record in result:
                        print(f"📦 数据库信息: {record['name']} {record['version']} ({record['edition']})")
            return True
        except Exception as e:
            print(f"❌ 连接失败: {e}")
            return False

    def test_connection_via_store(self):
        """测试本项目中的 NovelGraphStore 封装层，并随意插入一个测试节点"""
        print("\n尝试通过应用层 (NovelGraphStore) 建立连接...")
        try:
            store = NovelGraphStore.from_env()
            store.driver.verify_connectivity()
            print(f"✅ 成功初始化 NovelGraphStore！(Project ID: {store.project_id})")
            
            # 使用项目规定的方式插入一个测试节点
            print("尝试插入测试节点...")
            actions = [
                {
                    "op": "upsert_node",
                    "node": {
                        "id": "T-TEST-001",
                        "kind": "Character",
                        "name": "测试角色-阿图",
                        "description": "这是一个用于测试图数据库连接的临时节点"
                    }
                }
            ]
            result = store.update_graph(actions)
            if result.get("ok"):
                print(f"✅ 节点插入成功。应用详情: {result['applied']}")
            else:
                print(f"❌ 节点插入失败: {result.get('errors')}")

            store.close()
            return True
        except Exception as e:
            print(f"❌ 封装层操作失败: {e}")
            return False

if __name__ == "__main__":
    print("=== 开始测试图数据库连接 ===\n")
    tester = GraphConnectionTester()
    tester.test_connection_via_driver()
    tester.test_connection_via_store()
    print("\n=== 测试结束 ===")
