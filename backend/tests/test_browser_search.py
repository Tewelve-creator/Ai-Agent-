import pytest

from app.agents import browser_agent


@pytest.mark.anyio
async def test_search_skips_irrelevant_engine_results_and_uses_next_engine(monkeypatch) -> None:
    irrelevant = '''
    <li class="b_algo"><h2><a href="https://forum.imgburn.com/settings">ImgBurn Settings</a></h2>
    <p>Disc burning settings and guides.</p></li>
    '''
    relevant = '''
    <li class="b_algo"><h2><a href="https://example.com/rag">RAG 技术与向量检索</a></h2>
    <p>RAG hybrid search combines BM25 and vector retrieval.</p></li>
    '''
    calls = 0

    async def fake_fetch(_url: str) -> tuple[int, str]:
        nonlocal calls
        calls += 1
        return 200, irrelevant if calls == 1 else relevant

    monkeypatch.setattr(browser_agent, "_fetch_search_html", fake_fetch)
    monkeypatch.setattr(browser_agent, "cache_get", lambda _key: None)
    monkeypatch.setattr(browser_agent, "cache_set", lambda *_args, **_kwargs: None)

    results = await browser_agent.web_search("RAG技术", max_results=8)

    assert calls == 2
    assert len(results) == 1
    assert results[0]["title"] == "RAG 技术与向量检索"
    assert results[0]["relevance_score"] > 0


def test_rank_results_removes_irrelevant_items_when_requested() -> None:
    items = [
        {"title": "ImgBurn Settings", "url": "https://example.com/imgburn", "snippet": "disc", "rank": 1},
        {"title": "RAG 技术", "url": "https://example.com/rag", "snippet": "RAG 检索", "rank": 2},
    ]

    results = browser_agent._rank_results("RAG技术", items, 8, only_relevant=True)

    assert [item["title"] for item in results] == ["RAG 技术"]
