"""浏览器 Agent（周生栋）：联网搜索、页面抓取、研究模式，统一 TaskResult。"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urlparse
from uuid import uuid4

import httpx

from app.core.config import settings
from app.schemas.common import TaskResult
from app.services.cache_helper import cache_get, cache_set

logger = logging.getLogger(__name__)

# 简易进程内统计（演示用）
_STATS: dict[str, Any] = {
    "search_count": 0,
    "fetch_count": 0,
    "research_count": 0,
    "last_latency_ms": 0,
    "history": [],  # 最近任务
}

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


def _result(
    task_id: str,
    *,
    status: str,
    output: dict[str, Any],
    next_action: str | None = None,
    artifacts: list[dict[str, str]] | None = None,
) -> TaskResult:
    return TaskResult(
        task_id=task_id,
        agent="browser_agent",
        status=status,
        output=output,
        artifacts=artifacts or [],
        next_action=next_action,
    )


def _strip_html(html: str) -> str:
    text = re.sub(r"(?is)<script.*?>.*?</script>", " ", html)
    text = re.sub(r"(?is)<style.*?>.*?</style>", " ", text)
    text = re.sub(r"(?is)<noscript.*?>.*?</noscript>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"&quot;", '"', text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _extract_title(html: str) -> str:
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    if not m:
        return ""
    return _strip_html(m.group(1))[:200]


def _domain(url: str) -> str:
    try:
        return urlparse(url).netloc or ""
    except Exception:  # noqa: BLE001
        return ""


def _unwrap_ddg_link(href: str) -> str:
    """DuckDuckGo 结果常包一层 //duckduckgo.com/l/?uddg=..."""
    if "uddg=" in href:
        try:
            qs = parse_qs(urlparse(href).query)
            if "uddg" in qs:
                return unquote(qs["uddg"][0])
        except Exception:  # noqa: BLE001
            pass
    if href.startswith("//"):
        return "https:" + href
    return href


def _unwrap_bing_link(href: str) -> str:
    """Bing 跟踪链 /ck/a?...&u=a1XXXX → 真实 URL。"""
    href = href.replace("&amp;", "&")
    if "bing.com/ck/" in href or "/ck/a?" in href:
        try:
            qs = parse_qs(urlparse(href).query)
            raw = (qs.get("u") or [""])[0]
            if raw.startswith("a1"):
                import base64

                pad = "=" * (-len(raw[2:]) % 4)
                decoded = base64.urlsafe_b64decode(raw[2:] + pad).decode("utf-8", errors="ignore")
                if decoded.startswith("http"):
                    return decoded
        except Exception:  # noqa: BLE001
            pass
    return href


def _is_junk_result_url(link: str) -> bool:
    host = _domain(link).lower()
    junk = (
        "duckduckgo.com",
        "bing.com",
        "microsoft.com",
        "login.live.com",
        "account.microsoft",
    )
    return any(j in host for j in junk)


def _pack_result(title: str, link: str, snippet: str, rank: int) -> dict[str, Any] | None:
    title = _strip_html(title).strip()
    link = link.strip()
    snippet = _strip_html(snippet).strip()
    if not title or not link.startswith("http") or _is_junk_result_url(link):
        return None
    return {
        "title": title[:200],
        "url": link,
        "snippet": snippet[:360],
        "domain": _domain(link),
        "rank": rank,
    }


def _parse_ddg_html(html: str, max_results: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    pattern = re.compile(
        r'class="result__a"[^>]*href="(?P<href>[^"]+)"[^>]*>'
        r"(?P<title>.*?)</a>"
        r".*?class=\"result__snippet\"[^>]*>(?P<snippet>.*?)</(?:a|td|div)",
        re.S | re.I,
    )
    for block in pattern.finditer(html):
        item = _pack_result(
            block.group("title"),
            _unwrap_ddg_link(block.group("href")),
            block.group("snippet"),
            len(results) + 1,
        )
        if item:
            results.append(item)
        if len(results) >= max_results:
            break
    return results


def _parse_bing_html(html: str, max_results: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    blocks = re.findall(r'(?is)<li[^>]*class="[^"]*b_algo[^"]*"[^>]*>(.*?)</li>', html)
    for block in blocks:
        m = re.search(r'(?is)<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block)
        if not m:
            continue
        link = _unwrap_bing_link(m.group(1))
        title = m.group(2)
        sn = re.search(r'(?is)<p[^>]*>(.*?)</p>', block) or re.search(
            r'(?is)class="b_lineclamp[^"]*"[^>]*>(.*?)</(?:p|div)', block
        )
        snippet = sn.group(1) if sn else ""
        item = _pack_result(title, link, snippet, len(results) + 1)
        if item:
            results.append(item)
        if len(results) >= max_results:
            break
    return results


async def _fetch_search_html(url: str) -> tuple[int, str]:
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
        resp = await client.get(url, headers=headers)
        return resp.status_code, resp.text


def _push_history(item: dict[str, Any]) -> None:
    _STATS["history"] = ([item] + list(_STATS.get("history") or []))[:20]


def get_stats() -> dict[str, Any]:
    from app.services.browser_fetcher import playwright_available

    return {
        "search_count": _STATS["search_count"],
        "fetch_count": _STATS["fetch_count"],
        "research_count": _STATS["research_count"],
        "last_latency_ms": _STATS["last_latency_ms"],
        "history": list(_STATS.get("history") or [])[:10],
        "status": "online",
        "playwright_available": playwright_available(),
        "playwright_enabled": bool(getattr(settings, "browser_use_playwright", False)),
    }


async def web_search(query: str, max_results: int = 8) -> list[dict[str, Any]]:
    """多引擎搜索：优先必应（国内可达），DuckDuckGo 作回退。

    搜索引擎的原始结果不能直接视为可信候选：某些页面会返回热门词或
    与查询无关的缓存结果。因此在解析后先按查询词重排并过滤；当前引擎
    没有任何相关结果时，再继续尝试下一个引擎。
    """
    query = (query or "").strip()[:300]
    max_results = max(1, min(int(max_results), 20))
    cache_key = f"browser:search:v3:{hashlib.sha256(query.encode()).hexdigest()[:24]}"
    cached = cache_get(cache_key)
    if isinstance(cached, list) and cached and not (
        len(cached) == 1 and "未能解析" in str(cached[0].get("snippet") or "")
    ):
        return cached[:max_results]

    engines = [
        ("bing_cn", f"https://cn.bing.com/search?q={quote_plus(query)}&setlang=zh-CN", _parse_bing_html),
        ("bing", f"https://www.bing.com/search?q={quote_plus(query)}", _parse_bing_html),
        ("ddg_html", f"https://html.duckduckgo.com/html/?q={quote_plus(query)}", _parse_ddg_html),
        ("ddg_lite", f"https://lite.duckduckgo.com/lite/?q={quote_plus(query)}", _parse_ddg_html),
    ]

    results: list[dict[str, Any]] = []
    last_url = engines[0][1]
    for name, url, parser in engines:
        last_url = url
        try:
            status, html = await _fetch_search_html(url)
            if status >= 400 or not html:
                logger.info("search engine %s status=%s", name, status)
                continue
            # DDG 反爬常返回 202 + 无 result__a
            parsed = parser(html, max_results)
            if parsed:
                ranked = _rank_results(query, parsed, max_results, only_relevant=True)
                if ranked:
                    results = ranked
                    logger.info("search engine %s hit %s relevant results", name, len(results))
                    break
                logger.info("search engine %s returned %s irrelevant results", name, len(parsed))
                continue
            logger.info("search engine %s parsed 0 (status=%s len=%s)", name, status, len(html))
        except Exception as exc:  # noqa: BLE001
            logger.warning("search engine %s failed: %s", name, exc)

    if results:
        cache_set(cache_key, results, ttl_seconds=3600)
        return results

    logger.info("search found no relevant result for query=%r, last_engine=%s", query, last_url)
    return []


async def fetch_page(url: str, max_chars: int = 6000) -> dict[str, Any]:
    from app.services.browser_fetcher import fetch_page_smart

    return await fetch_page_smart(url, max(500, min(int(max_chars), 20000)))


_QUERY_TRANSLATIONS = {
    "企业知识库": "enterprise knowledge base",
    "最佳实践": "best practices",
    "向量检索": "vector search",
    "混合检索": "hybrid search",
    "重排序": "reranking",
    "性能优化": "performance optimization",
    "技术架构": "technical architecture",
    "编排案例": "orchestration examples",
    "实践案例": "case study",
}


def _query_terms(query: str) -> list[str]:
    terms = re.findall(r"[a-z][a-z0-9+._-]{1,}", query.lower())
    terms.extend(key for key in _QUERY_TRANSLATIONS if key in query)
    return list(dict.fromkeys(terms))


def _relevance_score(query: str, item: dict[str, Any]) -> int:
    title = str(item.get("title") or "").lower()
    snippet = str(item.get("snippet") or "").lower()
    url = str(item.get("url") or "").lower()
    score = 0
    for term in _query_terms(query):
        needle = term.lower()
        score += 5 if needle in title else 0
        score += 2 if needle in snippet else 0
        score += 1 if needle in url else 0
    return score


def _expanded_search_query(query: str) -> str:
    translated = [value for key, value in _QUERY_TRANSLATIONS.items() if key in query]
    technical_terms = re.findall(r"[A-Za-z][A-Za-z0-9+._-]{1,}", query)
    return " ".join(dict.fromkeys([*technical_terms, *translated])).strip()


def _rank_results(
    query: str,
    items: list[dict[str, Any]],
    limit: int,
    *,
    only_relevant: bool = False,
) -> list[dict[str, Any]]:
    unique: dict[str, dict[str, Any]] = {}
    for item in items:
        url = str(item.get("url") or "")
        if url and url not in unique:
            unique[url] = {**item, "relevance_score": _relevance_score(query, item)}
    ranked = sorted(
        unique.values(),
        key=lambda item: (-int(item.get("relevance_score") or 0), int(item.get("rank") or 999)),
    )
    # 只有在能提取到有效查询词时才过滤。纯中文的泛化查询保留原始结果，
    # 避免由于分词不足误把全部结果清空。
    if only_relevant and _query_terms(query):
        ranked = [item for item in ranked if int(item.get("relevance_score") or 0) > 0]
    ranked = ranked[:limit]
    for rank, item in enumerate(ranked, start=1):
        item["rank"] = rank
    return ranked


def _friendly_fetch_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status in {401, 403, 429, 451, 521, 522, 523, 525}:
            return f"目标网站拒绝或限制自动访问（HTTP {status}）"
        return f"目标网站返回 HTTP {status}"
    message = str(exc).split(" For more information", 1)[0].strip()
    return message[:180] or exc.__class__.__name__


async def research(query: str, max_results: int = 5, fetch_top: int = 3) -> dict[str, Any]:
    """研究模式：搜索 → 抓取前 N 页 → 汇总要点（可走 LLM）。"""
    import asyncio

    query = (query or "").strip()[:300]
    max_results = max(1, min(int(max_results), 20))
    fetch_top = max(1, min(int(fetch_top), 8))
    steps: list[dict[str, Any]] = []
    t0 = time.time()

    steps.append({"step": "plan", "status": "success", "message": f"规划联网研究任务：{query}"})
    initial_results = await web_search(query, max_results=max_results)
    results = _rank_results(query, initial_results, max_results)
    expanded_query = _expanded_search_query(query)
    relevant_count = sum(1 for item in results if int(item.get("relevance_score") or 0) > 0)
    if expanded_query and expanded_query.lower() != query.lower() and relevant_count < min(3, max_results):
        expanded_results = await web_search(expanded_query, max_results=max_results)
        results = _rank_results(query, [*initial_results, *expanded_results], max_results)
        steps.append(
            {
                "step": "search",
                "status": "success",
                "message": f"原查询相关性较低，已使用双语技术词扩展检索：{expanded_query}",
            }
        )
    steps.append(
        {
            "step": "search",
            "status": "success",
            "message": f"检索到 {len(results)} 条候选结果",
            "count": len(results),
        }
    )

    async def fetch_one(item: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        try:
            page = await fetch_page(item["url"], max_chars=3500)
            return ({
                "step": "fetch",
                "status": "success",
                "message": f"已抓取：{page.get('title') or item['url']}",
                "url": page.get("url"),
            }, {**page, "from_rank": item.get("rank"), "snippet": item.get("snippet")})
        except Exception as exc:  # noqa: BLE001
            return ({
                "step": "fetch",
                "status": "failed",
                "message": f"跳过无法抓取的来源：{item.get('domain') or item.get('url')} · {_friendly_fetch_error(exc)}",
                "url": item.get("url"),
            }, None)

    fetched = await asyncio.gather(*(fetch_one(item) for item in results[:fetch_top]))
    steps.extend(step for step, _ in fetched)
    pages = [page for _, page in fetched if page is not None]

    brief = await _synthesize(query, results, pages)
    steps.append({"step": "synthesize", "status": "success", "message": "已生成联网研究摘要"})

    latency = int((time.time() - t0) * 1000)
    return {
        "query": query,
        "results": results,
        "pages": pages,
        "brief": brief,
        "steps": steps,
        "latency_ms": latency,
        "source_count": len(pages),
    }


async def _synthesize(query: str, results: list[dict[str, Any]], pages: list[dict[str, Any]]) -> str:
    """有 LLM 则总结；否则抽取式摘要。"""
    context_parts = []
    for i, p in enumerate(pages[:3], start=1):
        context_parts.append(f"[{i}] {p.get('title')} ({p.get('url')})\n{(p.get('content') or '')[:1200]}")
    if not context_parts:
        for i, r in enumerate(results[:5], start=1):
            context_parts.append(f"[{i}] {r.get('title')}\n{r.get('snippet')}")
    context = "\n\n".join(context_parts)

    if settings.llm_api_key and settings.llm_model:
        try:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url or None, timeout=45.0, max_retries=1)
            prompt = (
                "你是联网研究助手。根据以下网页资料，用中文给出结构化简报："
                "1) 核心结论 2) 要点列表 3) 风险/争议 4) 参考来源编号。"
                "只使用与问题直接相关的资料，忽略网站导航、广告和无关内容；"
                "不要编造资料中没有的信息。\n\n"
                f"问题：{query}\n\n资料：\n{context}"
            )
            resp = await client.chat.completions.create(
                model=settings.llm_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
            )
            return (resp.choices[0].message.content or "").strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM synthesize failed: %s", exc)

    lines = [f"关于「{query}」的联网研究摘要（抽取式）：", ""]
    for i, p in enumerate(pages[:3], start=1):
        excerpt = (p.get("content") or "")[:280]
        lines.append(f"[{i}] {p.get('title')}")
        lines.append(f"来源：{p.get('url')}")
        lines.append(excerpt + ("…" if len(p.get("content") or "") > 280 else ""))
        lines.append("")
    if not pages:
        lines.append("未能抓取正文，以下为搜索摘要：")
        for r in results[:5]:
            lines.append(f"- {r.get('title')}: {r.get('snippet')}")
    lines.append("（配置 LLM_API_KEY / LLM_MODEL 后可生成更完整的研究简报）")
    return "\n".join(lines)


async def run_browser_task(task_id: str | None, action: str, params: dict[str, Any]) -> TaskResult:
    task_id = task_id or f"task_{uuid4().hex[:10]}"
    t0 = time.time()
    try:
        if action in {"search", "web_search"}:
            query = str(params.get("query") or params.get("question") or "").strip()
            if not query:
                return _result(task_id, status="failed", output={"error": "缺少 query"})
            items = await web_search(query, int(params.get("max_results", 8)))
            latency = int((time.time() - t0) * 1000)
            _STATS["search_count"] = int(_STATS["search_count"]) + 1
            _STATS["last_latency_ms"] = latency
            _push_history(
                {
                    "task_id": task_id,
                    "action": "search",
                    "query": query,
                    "status": "success",
                    "latency_ms": latency,
                }
            )
            summary = "\n".join(f"- {i['title']}: {i['snippet']}" for i in items)
            if not summary:
                summary = (
                    f"未找到与“{query}”直接相关的公开网页结果。"
                    "系统已过滤与查询无关的候选页；请补充更具体的关键词、英文术语或指定目标网站。"
                )
            return _result(
                task_id,
                status="success",
                output={
                    "query": query,
                    "results": items,
                    "summary": summary,
                    "latency_ms": latency,
                    "result_count": len(items),
                },
                next_action=(
                    "可对结果 URL 执行 fetch，或使用 research 一键研究"
                    if items
                    else "请优化关键词后重试，或使用「抓取页面」打开已知的公开 URL"
                ),
            )

        if action in {"fetch", "browse"}:
            url = str(params.get("url") or "").strip()
            if not url:
                return _result(task_id, status="failed", output={"error": "缺少 url"})
            page = await fetch_page(url, int(params.get("max_chars", 6000)))
            latency = int((time.time() - t0) * 1000)
            _STATS["fetch_count"] = int(_STATS["fetch_count"]) + 1
            _STATS["last_latency_ms"] = latency
            _push_history(
                {
                    "task_id": task_id,
                    "action": "fetch",
                    "query": url,
                    "status": "success",
                    "latency_ms": latency,
                }
            )
            return _result(
                task_id,
                status="success",
                output={**page, "latency_ms": latency},
                next_action="可把正文交给 RAG / 助手做进一步总结",
            )

        if action in {"research", "deep_search"}:
            query = str(params.get("query") or params.get("question") or "").strip()
            if not query:
                return _result(task_id, status="failed", output={"error": "缺少 query"})
            data = await research(
                query,
                max_results=int(params.get("max_results", 6)),
                fetch_top=int(params.get("fetch_top", 3)),
            )
            _STATS["research_count"] = int(_STATS["research_count"]) + 1
            _STATS["search_count"] = int(_STATS["search_count"]) + 1
            _STATS["fetch_count"] = int(_STATS["fetch_count"]) + len(data.get("pages") or [])
            _STATS["last_latency_ms"] = data.get("latency_ms", 0)
            _push_history(
                {
                    "task_id": task_id,
                    "action": "research",
                    "query": query,
                    "status": "success",
                    "latency_ms": data.get("latency_ms"),
                }
            )
            artifacts = [
                {"name": p.get("title") or p.get("url") or f"page_{i}", "url": p.get("url") or ""}
                for i, p in enumerate(data.get("pages") or [])
            ]
            return _result(
                task_id,
                status="success",
                output=data,
                artifacts=artifacts,
                next_action="可结合 RAG 做企业内外部综合问答",
            )

        if action == "stats":
            return _result(task_id, status="success", output=get_stats())

        return _result(task_id, status="failed", output={"error": f"未知 action: {action}"})
    except Exception as exc:  # noqa: BLE001
        logger.exception("browser_agent failed")
        _push_history(
            {
                "task_id": task_id,
                "action": action,
                "query": str(params.get("query") or params.get("url") or ""),
                "status": "failed",
                "latency_ms": int((time.time() - t0) * 1000),
            }
        )
        return _result(task_id, status="failed", output={"error": str(exc)})
