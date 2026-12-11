"""浏览器页面抓取：Playwright（JS 渲染）+ httpx 回退。"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

_PLAYWRIGHT_MANAGER: Any | None = None
_PLAYWRIGHT_BROWSER: Any | None = None
_PLAYWRIGHT_LOCK = asyncio.Lock()
_PLAYWRIGHT_SLOTS = asyncio.Semaphore(4)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_REDIRECTS = 5
ALLOWED_CONTENT_TYPES = (
    "text/html",
    "text/plain",
    "application/xhtml+xml",
    "application/xml",
    "text/xml",
)
PROXY_FAKE_IP_NETWORK = ipaddress.ip_network("198.18.0.0/15")


class BrowserFetchError(ValueError):
    """可安全展示给用户的抓取错误。"""


def _is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


async def validate_public_url(url: str) -> str:
    """只允许公网 HTTP(S)，同时防止 DNS 解析到内网或元数据地址。"""
    value = (url or "").strip()
    if len(value) > 2048:
        raise BrowserFetchError("URL 过长")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise BrowserFetchError("仅支持完整的 http/https 公网地址")
    if parsed.username or parsed.password:
        raise BrowserFetchError("URL 不允许包含用户名或密码")
    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost"):
        raise BrowserFetchError("不允许访问本机或内网地址")
    try:
        direct_ip = ipaddress.ip_address(host)
        addresses = [str(direct_ip)]
        host_is_ip = True
    except ValueError:
        host_is_ip = False
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(
                host,
                parsed.port or (443 if parsed.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
        except socket.gaierror as exc:
            raise BrowserFetchError("域名解析失败") from exc
        addresses = list({str(info[4][0]).split("%", 1)[0] for info in infos})
    def address_is_allowed(address: str) -> bool:
        ip = ipaddress.ip_address(address)
        # Clash 等本地代理的 Fake-IP DNS 会把公网域名映射到 RFC 2544
        # 基准测试网段。仅允许“域名解析结果”使用该网段；用户直接输入该 IP
        # 仍会被拦截，其他回环、内网与云元数据地址也继续禁止。
        return _is_public_ip(address) or (not host_is_ip and ip in PROXY_FAKE_IP_NETWORK)

    if not addresses or any(not address_is_allowed(address) for address in addresses):
        raise BrowserFetchError("不允许访问本机、内网或云元数据地址")
    return value


def _playwright_executable_path() -> str | None:
    configured = str(getattr(settings, "browser_playwright_executable_path", "") or "").strip()
    candidates = [
        configured,
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
        "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
        "C:/Program Files/Google/Chrome/Application/chrome.exe",
        "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    ]
    return next((item for item in candidates if item and Path(item).is_file()), None)


def playwright_available() -> bool:
    try:
        import playwright  # noqa: F401
        # Windows 优先复用系统浏览器；其他平台仍允许 Playwright 使用自己的运行时。
        return _playwright_executable_path() is not None or not sys.platform.startswith("win")
    except ImportError:
        return False


async def _get_shared_browser() -> Any:
    """复用一个浏览器进程，每次抓取只创建隔离 Context。"""
    global _PLAYWRIGHT_MANAGER, _PLAYWRIGHT_BROWSER
    async with _PLAYWRIGHT_LOCK:
        if _PLAYWRIGHT_BROWSER is not None and _PLAYWRIGHT_BROWSER.is_connected():
            return _PLAYWRIGHT_BROWSER
        from playwright.async_api import async_playwright

        if _PLAYWRIGHT_MANAGER is not None:
            try:
                await _PLAYWRIGHT_MANAGER.stop()
            except Exception:  # noqa: BLE001
                pass
        _PLAYWRIGHT_MANAGER = await async_playwright().start()
        _PLAYWRIGHT_BROWSER = await _PLAYWRIGHT_MANAGER.chromium.launch(
            headless=True,
            executable_path=_playwright_executable_path(),
        )
        return _PLAYWRIGHT_BROWSER


async def close_browser_runtime() -> None:
    """应用关闭时回收共享浏览器进程。"""
    global _PLAYWRIGHT_MANAGER, _PLAYWRIGHT_BROWSER
    async with _PLAYWRIGHT_LOCK:
        if _PLAYWRIGHT_BROWSER is not None:
            try:
                await _PLAYWRIGHT_BROWSER.close()
            except Exception:  # noqa: BLE001
                pass
        if _PLAYWRIGHT_MANAGER is not None:
            try:
                await _PLAYWRIGHT_MANAGER.stop()
            except Exception:  # noqa: BLE001
                pass
        _PLAYWRIGHT_BROWSER = None
        _PLAYWRIGHT_MANAGER = None


def _domain(url: str) -> str:
    try:
        return urlparse(url).netloc or ""
    except Exception:  # noqa: BLE001
        return ""


def _strip_html(html: str) -> str:
    text = re.sub(r"(?is)<script.*?>.*?</script>", " ", html)
    text = re.sub(r"(?is)<style.*?>.*?</style>", " ", text)
    text = re.sub(r"(?is)<noscript.*?>.*?</noscript>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _extract_title(html: str) -> str:
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    return _strip_html(m.group(1))[:200] if m else ""


def _pack(url: str, final_url: str, title: str, text: str, html: str, max_chars: int, engine: str) -> dict[str, Any]:
    links: list[str] = []
    for m in re.finditer(r'href=["\'](https?://[^"\']+)["\']', html, re.I):
        href = m.group(1)
        if _domain(href) and _domain(href) != _domain(final_url):
            links.append(href)
        if len(links) >= 8:
            break
    return {
        "url": final_url,
        "title": title or _domain(final_url) or final_url,
        "domain": _domain(final_url),
        "content": text[:max_chars],
        "char_count": min(len(text), max_chars),
        "full_char_count": len(text),
        "outbound_links": links,
        "fetch_engine": engine,
    }


async def fetch_page_httpx(url: str, max_chars: int = 6000) -> dict[str, Any]:
    headers = {"User-Agent": UA}
    current_url = await validate_public_url(url)
    async with httpx.AsyncClient(timeout=25.0, follow_redirects=False) as client:
        for redirect_count in range(MAX_REDIRECTS + 1):
            async with client.stream("GET", current_url, headers=headers) as resp:
                if resp.is_redirect:
                    if redirect_count >= MAX_REDIRECTS:
                        raise BrowserFetchError("页面重定向次数过多")
                    location = resp.headers.get("location")
                    if not location:
                        raise BrowserFetchError("页面返回了无目标的重定向")
                    current_url = await validate_public_url(urljoin(current_url, location))
                    continue
                resp.raise_for_status()
                content_type = resp.headers.get("content-type", "").split(";", 1)[0].lower()
                if content_type and not any(content_type.startswith(x) for x in ALLOWED_CONTENT_TYPES):
                    raise BrowserFetchError(f"不支持抓取该内容类型: {content_type}")
                content_length = int(resp.headers.get("content-length") or 0)
                if content_length > MAX_RESPONSE_BYTES:
                    raise BrowserFetchError("页面响应过大，已停止抓取")
                data = bytearray()
                async for chunk in resp.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_RESPONSE_BYTES:
                        raise BrowserFetchError("页面响应过大，已停止抓取")
                encoding = resp.encoding or "utf-8"
                html = bytes(data).decode(encoding, errors="replace")
                final_url = str(resp.url)
                break
        else:  # pragma: no cover - 循环边界保护
            raise BrowserFetchError("页面重定向次数过多")
    text = _strip_html(html)
    return _pack(url, final_url, _extract_title(html), text, html, min(max_chars, 20000), "httpx")


async def fetch_page_playwright(url: str, max_chars: int = 6000) -> dict[str, Any] | None:
    """Playwright 抓取（需 pip install playwright && playwright install chromium）。"""
    if not playwright_available():
        return None

    safe_url = await validate_public_url(url)
    try:
        async with _PLAYWRIGHT_SLOTS:
            browser = await _get_shared_browser()
            context = await browser.new_context(user_agent=UA, service_workers="block", accept_downloads=False)
            try:
                async def guard_request(route: Any) -> None:
                    request_url = route.request.url
                    if urlparse(request_url).scheme not in {"http", "https"}:
                        await route.continue_()
                        return
                    try:
                        await validate_public_url(request_url)
                        await route.continue_()
                    except BrowserFetchError:
                        await route.abort()

                await context.route("**/*", guard_request)
                page = await context.new_page()
                await page.goto(safe_url, wait_until="domcontentloaded", timeout=25000)
                await page.wait_for_timeout(800)
                title = await page.title()
                text = await page.inner_text("body")
                final_url = await validate_public_url(page.url)
                html = await page.content()
            finally:
                await context.close()
        text = re.sub(r"\s+", " ", (text or "")).strip()
        if not text:
            return None
        return _pack(url, final_url, title, text, html, min(max_chars, 20000), "playwright")
    except BrowserFetchError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("Playwright 抓取失败 %s: %s", url, exc)
        return None


async def fetch_page_smart(url: str, max_chars: int = 6000) -> dict[str, Any]:
    """优先 Playwright（可配置），正文过短时自动切换引擎。"""
    use_pw = bool(getattr(settings, "browser_use_playwright", False))
    if use_pw:
        pw = await fetch_page_playwright(url, max_chars)
        if pw and pw.get("full_char_count", 0) > 120:
            return pw

    httpx_result = await fetch_page_httpx(url, max_chars)
    if httpx_result.get("full_char_count", 0) >= 200:
        return httpx_result

    if not use_pw and playwright_available():
        pw = await fetch_page_playwright(url, max_chars)
        if pw and pw.get("full_char_count", 0) > httpx_result.get("full_char_count", 0):
            return pw
    return httpx_result
