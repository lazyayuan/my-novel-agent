#!/usr/bin/env python3
"""MCP server for crawling new-book hotspot lists."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Annotated, Any, Callable, Literal
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from pydantic import Field

try:
    from mcp.server.fastmcp import FastMCP
except Exception:
    FastMCP = None


QIDIAN_TOPHUB_BASE_URL = "https://tophub.today"
QIDIAN_TOPHUB_RANKS_ENV = "QIDIAN_TOPHUB_RANKS"
FANQIE_RANK_API = "https://fanqienovel.com/api/rank/category/list"
FANQIE_RANK_NAME = "男频新书榜"
MAX_LIMIT = 100

FANQIE_MALE_NEW_BOOK_CATEGORIES = [
    ("1141", "西方奇幻"),
    ("1140", "东方仙侠"),
    ("8", "科幻末世"),
    ("261", "都市日常"),
    ("124", "都市修真"),
    ("1014", "都市高武"),
    ("273", "历史古代"),
    ("27", "战神赘婿"),
    ("263", "都市种田"),
    ("258", "传统玄幻"),
    ("272", "历史脑洞"),
    ("539", "悬疑脑洞"),
    ("262", "都市脑洞"),
    ("257", "玄幻脑洞"),
    ("751", "悬疑灵异"),
    ("504", "抗战谍战"),
    ("746", "游戏体育"),
    ("718", "动漫衍生"),
    ("1016", "男频衍生"),
]

_FANQIE_CATEGORY_BY_ID = {category_id: name for category_id, name in FANQIE_MALE_NEW_BOOK_CATEGORIES}
_FANQIE_CATEGORY_BY_NAME = {name: category_id for category_id, name in FANQIE_MALE_NEW_BOOK_CATEGORIES}

# Local map for Fanqie private-use glyph obfuscation. Unknown private-use
# characters are preserved and counted in crawl metadata.
FANQIE_FONT_DECODE_TABLE = {
    "\ue3e9": "在",
    "\ue3ea": "主",
    "\ue3f9": "还",
    "\ue3fd": "岁",
    "\ue405": "战",
    "\ue40c": "世",
    "\ue411": "什",
    "\ue418": "当",
    "\ue41e": "是",
    "\ue421": "学",
    "\ue424": "爱",
    "\ue426": "命",
    "\ue42c": "被",
    "\ue42d": "1",
    "\ue436": "了",
    "\ue43b": "话",
    "\ue43f": "叫",
    "\ue449": "个",
    "\ue44a": "说",
    "\ue453": "师",
    "\ue458": "面",
    "\ue466": "万",
    "\ue475": "日",
    "\ue480": "有",
    "\ue485": "位",
    "\ue487": "你",
    "\ue48d": "女",
    "\ue490": "比",
    "\ue491": "父",
    "\ue4a2": "从",
    "\ue4a4": "知",
    "\ue4b7": "得",
    "\ue4bf": "让",
    "\ue4c3": "就",
    "\ue4de": "一",
    "\ue4e1": "动",
    "\ue4e7": "自",
    "\ue4e8": "解",
    "\ue4e9": "成",
    "\ue4eb": "天",
    "\ue4ec": "能",
    "\ue4f2": "母",
    "\ue4f3": "的",
    "\ue4fe": "多",
    "\ue506": "界",
    "\ue508": "小",
    "\ue50d": "么",
    "\ue50f": "生",
    "\ue51e": "这",
    "\ue521": "我",
    "\ue522": "神",
    "\ue524": "长",
    "\ue525": "觉",
    "\ue527": "年",
    "\ue529": "无",
    "\ue534": "己",
    "\ue53e": "高",
    "\ue54c": "子",
    "\ue54e": "每",
    "\ue554": "中",
    "\ue559": "海",
}


@dataclass
class CrawlResult:
    items: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)


def resolve_fanqie_category(value: str) -> tuple[str, str]:
    raw = str(value or "").strip()
    if raw in _FANQIE_CATEGORY_BY_ID:
        return raw, _FANQIE_CATEGORY_BY_ID[raw]
    if raw in _FANQIE_CATEGORY_BY_NAME:
        category_id = _FANQIE_CATEGORY_BY_NAME[raw]
        return category_id, raw
    supported = "、".join(name for _category_id, name in FANQIE_MALE_NEW_BOOK_CATEGORIES)
    raise ValueError(f"Unsupported fanqie_category: {raw}. Supported: {supported}")


def decode_fanqie_text(text: Any) -> tuple[str, int]:
    decoded = []
    unknown_count = 0
    for ch in str(text or ""):
        replacement = FANQIE_FONT_DECODE_TABLE.get(ch)
        if replacement is not None:
            decoded.append(replacement)
            continue
        if 0xE000 <= ord(ch) <= 0xF8FF:
            unknown_count += 1
        decoded.append(ch)
    return _clean_text("".join(decoded)), unknown_count


def parse_qidian_tophub_html(
    html: str,
    *,
    rank_name: str,
    rank_url: str,
    start_rank: int = 1,
    intro_max_chars: int = 300,
) -> list[dict]:
    soup = BeautifulSoup(html or "", "html.parser")
    items = []
    seen = set()
    for row in soup.select("table tr"):
        if row is None or id(row) in seen:
            continue
        seen.add(id(row))
        title_link = row.select_one("td.al div a[href]") or row.select_one("td.al a[href]")
        if title_link is None:
            continue
        book_name = _clean_text(title_link.get_text(" ", strip=True))
        if not book_name:
            continue
        rank_node = row.select_one("td")
        rank = _rank_from_text(rank_node.get_text(" ", strip=True) if rank_node else "", start_rank + len(items))
        intro_node = row.select_one(".item-desc")
        intro = _truncate(_clean_text(intro_node.get_text(" ", strip=True) if intro_node else ""), intro_max_chars)
        items.append(
            {
                "source": "qidian",
                "rank_name": _clean_text(rank_name),
                "rank": rank,
                "book_name": book_name,
                "category": "",
                "intro": intro,
                "url": _normalize_url(title_link.get("href"), rank_url),
            }
        )
    return items


def fetch_fanqie_hotspots(
    *,
    fanqie_category: str,
    limit: int = MAX_LIMIT,
    intro_max_chars: int = 300,
    request_get: Callable[..., Any] | None = None,
) -> CrawlResult:
    category_id, category_name = resolve_fanqie_category(fanqie_category)
    safe_limit = _normalize_limit(limit)
    if request_get is None:
        import requests

        request_get = requests.get

    params = {
        "app_id": "1967",
        "rank_list_type": "3",
        "offset": "0",
        "limit": safe_limit,
        "category_id": category_id,
        "rank_version": "",
        "gender": "1",
        "rankMold": "1",
    }
    headers = {
        "User-Agent": _desktop_user_agent(),
        "Referer": f"https://fanqienovel.com/rank/1_1_{category_id}",
    }
    response = request_get(FANQIE_RANK_API, params=params, headers=headers, timeout=20)
    response.raise_for_status()
    payload = response.json()
    if int(payload.get("code", -1)) != 0:
        raise RuntimeError(f"Fanqie API error: {payload.get('message') or payload.get('code')}")

    data = payload.get("data") or {}
    books = list(data.get("book_list") or [])[:safe_limit]
    items = []
    unknown_count = 0
    for index, book in enumerate(books, start=1):
        book_name, name_unknown = decode_fanqie_text(book.get("bookName"))
        intro, intro_unknown = decode_fanqie_text(book.get("abstract"))
        unknown_count += name_unknown + intro_unknown
        book_id = str(book.get("bookId") or "").strip()
        items.append(
            {
                "source": "fanqie",
                "rank_name": FANQIE_RANK_NAME,
                "rank": _to_int(book.get("currentPos"), index),
                "book_name": book_name,
                "category": category_name,
                "intro": _truncate(intro, intro_max_chars),
                "url": f"https://fanqienovel.com/page/{book_id}" if book_id else "",
            }
        )

    return CrawlResult(
        items=items,
        meta={
            "fanqie_category_id": category_id,
            "fanqie_category": category_name,
            "rank_version": data.get("rankVersion") or "",
            "total_num": _to_int(data.get("total_num"), len(items)),
            "decode_unknown_count": unknown_count,
        },
    )


def fetch_qidian_hotspots(
    *,
    limit: int = MAX_LIMIT,
    intro_max_chars: int = 300,
    request_get: Callable[..., Any] | None = None,
) -> CrawlResult:
    safe_limit = _normalize_limit(limit)
    rank_configs = _qidian_tophub_rank_configs()
    items = []
    errors = []

    if not rank_configs:
        return CrawlResult(
            errors=[
                f"{QIDIAN_TOPHUB_RANKS_ENV} is required for Qidian TopHub crawling. "
                "Example: 签约作者新书榜=https://tophub.today/n/MZd7B93vrO;"
                "新人作者新书榜=https://tophub.today/n/RrvWVk1o5z"
            ],
            meta={"qidian_source": "tophub", "requested_limit": safe_limit},
        )

    if request_get is None:
        import requests

        request_get = requests.get

    headers = {
        "User-Agent": _desktop_user_agent(),
        "Referer": QIDIAN_TOPHUB_BASE_URL,
    }
    for rank_config in rank_configs:
        if len(items) >= safe_limit:
            break
        url = rank_config["url"]
        try:
            response = request_get(url, headers=headers, timeout=20)
            response.raise_for_status()
            html = str(getattr(response, "text", "") or "")
            rank_name = rank_config["rank_name"] or _qidian_tophub_rank_name_from_html(html)
            parsed = parse_qidian_tophub_html(
                html,
                rank_name=rank_name,
                rank_url=url,
                start_rank=len(items) + 1,
                intro_max_chars=intro_max_chars,
            )
            if not parsed:
                errors.append(f"No TopHub Qidian books parsed from {url}.")
                continue
            items.extend(parsed)
        except Exception as exc:
            errors.append(f"TopHub Qidian crawl failed for {url}: {exc}")

    return CrawlResult(
        items=items[:safe_limit],
        errors=errors,
        meta={
            "qidian_source": "tophub",
            "qidian_tophub_ranks": rank_configs,
            "requested_limit": safe_limit,
        },
    )


def crawl_new_book_hotspots(
    *,
    source: str = "both",
    fanqie_category: str = "",
    limit: int = MAX_LIMIT,
    intro_max_chars: int = 300,
    qidian_fetcher: Callable[..., CrawlResult] | None = None,
    fanqie_fetcher: Callable[..., CrawlResult] | None = None,
) -> str:
    safe_limit = _normalize_limit(limit)
    safe_intro_max_chars = max(0, int(intro_max_chars))
    selected = str(source or "both").strip().lower()
    items = []
    errors = []
    meta = {
        "source": selected,
        "limit": safe_limit,
        "intro_max_chars": safe_intro_max_chars,
    }

    if selected not in {"qidian", "fanqie", "both"}:
        errors.append(f"Unsupported source: {source}. Use qidian, fanqie, or both.")
        return _json_response(items=items, errors=errors, meta=meta)

    if selected in {"qidian", "both"}:
        fetcher = qidian_fetcher or fetch_qidian_hotspots
        result = _safe_fetch(lambda: fetcher(limit=safe_limit, intro_max_chars=safe_intro_max_chars))
        items.extend(result.items)
        errors.extend(result.errors)
        meta["qidian"] = result.meta

    if selected in {"fanqie", "both"}:
        if not str(fanqie_category or "").strip():
            errors.append("fanqie_category is required when source is fanqie or both.")
        else:
            fetcher = fanqie_fetcher or fetch_fanqie_hotspots
            result = _safe_fetch(
                lambda: fetcher(
                    fanqie_category=fanqie_category,
                    limit=safe_limit,
                    intro_max_chars=safe_intro_max_chars,
                )
            )
            items.extend(result.items)
            errors.extend(result.errors)
            meta["fanqie"] = result.meta

    return _json_response(items=items, errors=errors, meta=meta)


def _safe_fetch(fetcher: Callable[[], CrawlResult]) -> CrawlResult:
    try:
        return fetcher()
    except Exception as exc:
        return CrawlResult(errors=[str(exc)])


def _json_response(*, items: list[dict], errors: list[str], meta: dict) -> str:
    return json.dumps(
        {
            "ok": not errors,
            "items": items,
            "errors": errors,
            "meta": meta,
        },
        ensure_ascii=False,
    )


def _normalize_limit(limit: int) -> int:
    try:
        value = int(limit)
    except Exception:
        value = MAX_LIMIT
    return max(1, min(MAX_LIMIT, value))


def _truncate(text: str, max_chars: int) -> str:
    value = _clean_text(text)
    try:
        size = int(max_chars)
    except Exception:
        size = 300
    if size <= 0:
        return ""
    if len(value) <= size:
        return value
    return value[:size].rstrip() + "..."


def _clean_text(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _normalize_url(href: Any, base_url: str) -> str:
    raw = str(href or "").strip()
    if raw.startswith("//"):
        return "https:" + raw
    return urljoin(base_url, raw)


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _rank_from_text(text: str, default: int) -> int:
    match = re.search(r"\d+", str(text or ""))
    if not match:
        return default
    return _to_int(match.group(0), default)


def _desktop_user_agent() -> str:
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    )


def _qidian_tophub_rank_configs() -> list[dict]:
    raw = os.getenv(QIDIAN_TOPHUB_RANKS_ENV, "").strip()
    configs = []
    for entry in re.split(r"[;\n]+", raw):
        value = entry.strip()
        if not value:
            continue
        if "=" in value:
            rank_name, url = value.split("=", 1)
        else:
            rank_name, url = "", value
        url = url.strip()
        if not url:
            continue
        configs.append({"rank_name": _clean_text(rank_name), "url": url})
    return configs


def _qidian_tophub_rank_name_from_html(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    title = _clean_text(soup.title.get_text(" ", strip=True) if soup.title else "")
    return re.sub(r"\s*-\s*今日热榜\s*$", "", title).strip()


if FastMCP is not None:
    mcp = FastMCP("novel-hotspots")

    @mcp.tool(name="crawl_new_book_hotspots")
    def _crawl_new_book_hotspots_tool(
        source: Annotated[
            Literal["both", "qidian", "fanqie"],
            Field(description="要抓取的来源：both=起点和番茄，qidian=仅起点，fanqie=仅番茄。"),
        ] = "both",
        fanqie_category: Annotated[
            str,
            Field(description="番茄男频新书榜分类名或分类ID；source 为 fanqie/both 时必填，例如 西方奇幻 或 1141。"),
        ] = "",
        limit: Annotated[
            int,
            Field(description="最多返回书籍数量，范围 1 到 100。", ge=1, le=MAX_LIMIT),
        ] = MAX_LIMIT,
        intro_max_chars: Annotated[
            int,
            Field(description="每本书简介最大字符数，0 表示不返回简介。", ge=0),
        ] = 300,
    ) -> str:
        """Crawl Qidian and/or Fanqie new-book hotspot lists."""
        return crawl_new_book_hotspots(
            source=source,
            fanqie_category=fanqie_category,
            limit=limit,
            intro_max_chars=intro_max_chars,
        )

else:
    mcp = None


def main():
    if mcp is None:
        raise RuntimeError("mcp is not installed; install project dependencies before running this server.")
    mcp.run()


if __name__ == "__main__":
    main()
