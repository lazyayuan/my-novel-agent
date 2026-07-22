import asyncio
import json
import os
import unittest
from unittest.mock import patch

from my_novel_agent.mcp_server import novel_hotspots_server as hotspots

LIVE_SMOKE_ENV = "RUN_LIVE_SMOKE"


def _hotspots_live_ready() -> bool:
    return os.getenv(LIVE_SMOKE_ENV) == "1"


class FanqieCategoryTests(unittest.TestCase):
    def test_resolve_fanqie_category_accepts_name_and_id(self):
        by_name = hotspots.resolve_fanqie_category("西方奇幻")
        by_id = hotspots.resolve_fanqie_category("1141")

        self.assertEqual(("1141", "西方奇幻"), by_name)
        self.assertEqual(by_name, by_id)

    def test_resolve_fanqie_category_rejects_unknown_value(self):
        with self.assertRaises(ValueError) as ctx:
            hotspots.resolve_fanqie_category("不存在")

        self.assertIn("Unsupported fanqie_category", str(ctx.exception))


class FanqieNormalizationTests(unittest.TestCase):
    def test_fetch_fanqie_api_normalizes_json_limit_and_decodes_font_text(self):
        payload = {
            "code": 0,
            "data": {
                "book_list": [
                    {
                        "currentPos": 1,
                        "bookId": "1001",
                        "bookName": "巫",
                        "abstract": "识",
                        "author": "作者",
                    },
                    {
                        "currentPos": 2,
                        "bookId": "1002",
                        "bookName": "保留",
                        "abstract": "太长太长太长",
                    },
                ],
                "rankVersion": "1779452400",
                "total_num": 100,
            },
        }
        calls = []

        def fake_get(url, params=None, headers=None, timeout=None):
            calls.append({"url": url, "params": dict(params or {}), "timeout": timeout})

            class Response:
                def raise_for_status(self):
                    return None

                def json(self):
                    return payload

            return Response()

        result = hotspots.fetch_fanqie_hotspots(
            fanqie_category="西方奇幻",
            limit=1,
            intro_max_chars=4,
            request_get=fake_get,
        )

        self.assertEqual(1, len(result.items))
        self.assertEqual("巫师", result.items[0]["book_name"])
        self.assertEqual("让你学知...", result.items[0]["intro"])
        self.assertEqual("西方奇幻", result.items[0]["category"])
        self.assertEqual("https://fanqienovel.com/page/1001", result.items[0]["url"])
        self.assertEqual(0, result.meta["decode_unknown_count"])
        self.assertEqual("1141", calls[0]["params"]["category_id"])
        self.assertEqual(1, calls[0]["params"]["limit"])


class QidianParserTests(unittest.TestCase):
    def test_parse_qidian_tophub_html_extracts_books(self):
        html = """
        <table>
          <tr>
            <td align="center">1.</td>
            <td align="center" class="al"><img src="cover.webp" /></td>
            <td class="al">
              <div><a href="https://www.qidian.com/book/123/">第一本书</a></div>
              <div class="item-desc">第一段简介</div>
              <div class="item-extra">作者甲</div>
            </td>
            <td align="right"><a href="https://www.qidian.com/book/123/">查看详细</a></td>
          </tr>
          <tr>
            <td align="center">2.</td>
            <td align="center" class="al"></td>
            <td class="al">
              <div><a href="/book/456/">第二本书</a></div>
              <div class="item-desc">第二段简介很长很长</div>
              <div class="item-extra">作者乙</div>
            </td>
            <td align="right"><a href="/book/456/">查看详细</a></td>
          </tr>
        </table>
        """

        items = hotspots.parse_qidian_tophub_html(
            html,
            rank_name="签约作者新书榜",
            rank_url="https://tophub.today/n/MZd7B93vrO",
            intro_max_chars=5,
        )

        self.assertEqual(2, len(items))
        self.assertEqual("qidian", items[0]["source"])
        self.assertEqual("签约作者新书榜", items[0]["rank_name"])
        self.assertEqual(1, items[0]["rank"])
        self.assertEqual("第一本书", items[0]["book_name"])
        self.assertEqual("", items[0]["category"])
        self.assertEqual("第一段简介", items[0]["intro"])
        self.assertEqual("https://www.qidian.com/book/123/", items[0]["url"])
        self.assertEqual("第二段简介...", items[1]["intro"])

    def test_qidian_tophub_rank_config_reads_manual_env(self):
        with patch.dict(
            os.environ,
            {
                "QIDIAN_TOPHUB_RANKS": (
                    "签约作者新书榜=https://tophub.today/n/MZd7B93vrO;"
                    "新人作者新书榜=https://tophub.today/n/RrvWVk1o5z"
                ),
            },
        ):
            configs = hotspots._qidian_tophub_rank_configs()

        self.assertEqual(
            [
                {"rank_name": "签约作者新书榜", "url": "https://tophub.today/n/MZd7B93vrO"},
                {"rank_name": "新人作者新书榜", "url": "https://tophub.today/n/RrvWVk1o5z"},
            ],
            configs,
        )

    def test_fetch_qidian_hotspots_uses_configured_tophub_rank_urls(self):
        calls = []
        html = """
        <table>
          <tr>
            <td>1.</td><td class="al"></td>
            <td class="al">
              <div><a href="https://www.qidian.com/book/123/">第一本书</a></div>
              <div class="item-desc">简介</div>
            </td>
            <td></td>
          </tr>
        </table>
        """

        def fake_get(url, headers=None, timeout=None):
            calls.append({"url": url, "headers": dict(headers or {}), "timeout": timeout})

            class Response:
                text = html

                def raise_for_status(self):
                    return None

            return Response()

        with patch.dict(
            os.environ,
            {"QIDIAN_TOPHUB_RANKS": "签约作者新书榜=https://tophub.today/n/MZd7B93vrO"},
        ):
            result = hotspots.fetch_qidian_hotspots(limit=1, intro_max_chars=20, request_get=fake_get)

        self.assertEqual([], result.errors)
        self.assertEqual(1, len(result.items))
        self.assertEqual("签约作者新书榜", result.items[0]["rank_name"])
        self.assertEqual("https://tophub.today/n/MZd7B93vrO", calls[0]["url"])
        self.assertEqual("tophub", result.meta["qidian_source"])


class MCPToolTests(unittest.TestCase):
    def test_fastmcp_tool_schema_describes_arguments(self):
        if hotspots.mcp is None:
            self.skipTest("mcp is not installed")

        tools = asyncio.run(hotspots.mcp.list_tools())
        tool = next(item for item in tools if item.name == "crawl_new_book_hotspots")
        properties = tool.inputSchema["properties"]

        self.assertIn("description", properties["source"])
        self.assertEqual(["both", "qidian", "fanqie"], properties["source"]["enum"])
        self.assertIn("description", properties["fanqie_category"])
        self.assertEqual(1, properties["limit"]["minimum"])
        self.assertEqual(100, properties["limit"]["maximum"])
        self.assertIn("description", properties["limit"])
        self.assertEqual(0, properties["intro_max_chars"]["minimum"])
        self.assertIn("description", properties["intro_max_chars"])

    def test_tool_returns_unified_json_with_mock_fetchers(self):
        def fanqie_fetcher(fanqie_category, limit, intro_max_chars):
            return hotspots.CrawlResult(
                items=[
                    {
                        "source": "fanqie",
                        "rank_name": "男频新书榜",
                        "rank": 1,
                        "book_name": "番茄书",
                        "category": fanqie_category,
                        "intro": "简介",
                        "url": "https://fanqienovel.com/page/1",
                    }
                ],
                meta={"fanqie_category": fanqie_category},
            )

        output = hotspots.crawl_new_book_hotspots(
            source="fanqie",
            fanqie_category="西方奇幻",
            limit=100,
            intro_max_chars=300,
            fanqie_fetcher=fanqie_fetcher,
        )
        data = json.loads(output)

        self.assertTrue(data["ok"])
        self.assertEqual([], data["errors"])
        self.assertEqual(1, len(data["items"]))
        self.assertEqual("番茄书", data["items"][0]["book_name"])
        self.assertEqual("fanqie", data["meta"]["source"])


@unittest.skipUnless(
    _hotspots_live_ready(),
    "Set RUN_LIVE_SMOKE=1 to run real-site hotspots smoke tests.",
)
class NovelHotspotsLiveSmokeTests(unittest.TestCase):
    def test_live_fanqie_fetch_smoke(self):
        result = hotspots.fetch_fanqie_hotspots(
            fanqie_category="西方奇幻",
            limit=3,
            intro_max_chars=60,
        )

        self.assertEqual([], result.errors, result)
        self.assertGreater(len(result.items), 0, result)
        self.assertLessEqual(len(result.items), 3, result)
        self.assertEqual("fanqie", result.items[0]["source"])
        self.assertEqual("男频新书榜", result.items[0]["rank_name"])
        self.assertTrue(result.items[0]["book_name"])
        self.assertTrue(result.items[0]["url"].startswith("https://fanqienovel.com/page/"))

    def test_live_qidian_fetch_smoke(self):
        result = hotspots.fetch_qidian_hotspots(limit=3, intro_max_chars=60)

        if result.items:
            self.assertLessEqual(len(result.items), 3, result)
            self.assertEqual("qidian", result.items[0]["source"])
            self.assertIn(result.items[0]["rank_name"], {"签约作者新书榜", "新人作者新书榜"})
            self.assertTrue(result.items[0]["book_name"])
            self.assertTrue(result.items[0]["url"].startswith("https://"))
            return

        # TopHub is an external site, so live smoke may fail outside code control.
        self.assertTrue(result.errors, result)
        self.assertTrue(
            any("TopHub" in msg or "QIDIAN_TOPHUB_RANKS" in msg for msg in result.errors),
            result,
        )


if __name__ == "__main__":
    unittest.main()
