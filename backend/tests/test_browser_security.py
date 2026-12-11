import pytest
from fastapi import HTTPException

from app.api.v1.endpoints.browser import _wrap
from app.schemas.common import TaskResult
from app.services import browser_fetcher
from app.services.browser_fetcher import BrowserFetchError, validate_public_url


@pytest.mark.anyio
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://10.0.0.2/internal",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "file:///etc/passwd",
    ],
)
async def test_validate_public_url_rejects_private_targets(url: str) -> None:
    with pytest.raises(BrowserFetchError):
        await validate_public_url(url)


@pytest.mark.anyio
async def test_validate_public_url_accepts_public_http_ip() -> None:
    assert await validate_public_url("https://8.8.8.8/") == "https://8.8.8.8/"


@pytest.mark.anyio
async def test_validate_public_url_allows_proxy_fake_ip_for_domain(monkeypatch) -> None:
    class FakeLoop:
        async def getaddrinfo(self, *args, **kwargs):
            return [(None, None, None, None, ("198.18.1.63", 443))]

    monkeypatch.setattr(browser_fetcher.asyncio, "get_running_loop", lambda: FakeLoop())
    assert await validate_public_url("https://example.com/page") == "https://example.com/page"


@pytest.mark.anyio
async def test_validate_public_url_rejects_direct_proxy_fake_ip() -> None:
    with pytest.raises(BrowserFetchError):
        await validate_public_url("https://198.18.1.63/page")


def test_browser_failure_uses_http_error_status() -> None:
    result = TaskResult(
        task_id="task-test",
        agent="browser_agent",
        status="failed",
        output={"error": "不允许访问本机或内网地址"},
    )
    with pytest.raises(HTTPException) as caught:
        _wrap(result)
    assert caught.value.status_code == 400
    assert "内网" in str(caught.value.detail)
