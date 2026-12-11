import json, sys, io, urllib.request, uuid, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", write_through=True)

OWNER_A = "11111111-2222-4333-8444-555555555555"
OWNER_B = "66666666-7777-4888-8999-aaaaaaaaaaaa"
BASE = "http://localhost:8000"

def req(path, payload=None, headers=None, method=None, timeout=120, raw=False):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    h = {"Content-Type": "application/json"} if data else {}
    if headers: h.update(headers)
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            body = resp.read()
            if raw:
                return resp.status, body
            try:
                return resp.status, json.loads(body.decode("utf-8"))
            except Exception:
                return resp.status, body.decode("utf-8", "ignore")[:200]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")[:200]

def ha(owner): return {"X-Owner-Id": owner}

def main():
    t0 = time.time()
    print(f"[{time.time()-t0:.0f}s] === 1. docx 生成 + 鉴权下载 ===")
    st, d = req("/api/v1/assistant/docx/generate",
                {"title": "验收测试", "content": "这是一份用于验证下载鉴权修复的测试文档，内容不少于一百字。本次验证覆盖本人下载、他人下载两个场景。" * 2},
                ha(OWNER_A))
    print(f"  docx 生成: {st} (code={d.get('code') if isinstance(d, dict) else '-'})")
    if isinstance(d, dict) and d.get("data"):
        name = d["data"]["name"]
        st_a, _ = req(f"/api/v1/assistant/docx/download/{name}", headers=ha(OWNER_A), raw=True)
        st_b, _ = req(f"/api/v1/assistant/docx/download/{name}", headers=ha(OWNER_B), raw=True)
        st_none, _ = req(f"/api/v1/assistant/docx/download/{name}", headers={}, raw=True)
        print(f"  本人下载: {st_a}（期望 200）| 他人下载: {st_b}（期望 404）| 无身份: {st_none}（期望 401/404）")

    print(f"[{time.time()-t0:.0f}s] === 2. PPT 生成 + 鉴权下载 ===")
    outline = {"title": "验收PPT", "slides": [
        {"page": 1, "title": "封面", "content": "验收"},
        {"page": 2, "title": "内容", "content": "下载鉴权验证"},
    ]}
    st, d = req("/api/v1/ppt/generate", {"title": "验收PPT", "outline": outline}, ha(OWNER_A), timeout=300)
    print(f"  ppt 生成: {st}")
    if isinstance(d, dict) and d.get("data"):
        name = d["data"]["filename"]
        st_a, _ = req(f"/api/v1/ppt/download/{name}", headers=ha(OWNER_A), raw=True)
        st_b, _ = req(f"/api/v1/ppt/download/{name}", headers=ha(OWNER_B), raw=True)
        print(f"  本人下载: {st_a}（期望 200）| 他人下载: {st_b}（期望 404）")

    print(f"[{time.time()-t0:.0f}s] === 3. 分享 token 续聊 ===")
    st, d = req("/api/v1/assistant/conversations", {"title": "分享验收"}, ha(OWNER_A))
    conv = d["data"]["id"]
    st, d = req("/api/v1/assistant/chat", {"message": "你好，这是分享测试", "conversation_id": conv, "stream": False}, ha(OWNER_A), timeout=300)
    print(f"  建会话+消息: {st}")
    st, d = req(f"/api/v1/assistant/conversations/{conv}/share", method="POST", headers=ha(OWNER_A))
    token = d["data"]["token"]
    print(f"  创建分享: {st}, token={token[:12]}...")
    st_b, _ = req(f"/api/v1/assistant/conversations/{conv}", headers=ha(OWNER_B))
    print(f"  他人无token访问: {st_b}（期望 403/404）")
    st_s, d = req(f"/api/v1/assistant/conversations/{conv}", headers={"X-Owner-Id": OWNER_B, "X-Share-Token": token})
    n = len(d["data"]["messages"]) if isinstance(d, dict) and d.get("data") else 0
    print(f"  他人带token访问: {st_s}（期望 200）, 消息数={n}")
    st_c, d = req("/api/v1/assistant/chat",
                  {"message": "分享续聊测试", "conversation_id": conv, "stream": False},
                  {"X-Owner-Id": OWNER_B, "X-Share-Token": token}, timeout=300)
    print(f"  带token续聊: {st_c}（期望 200）")

    print(f"[{time.time()-t0:.0f}s] === 4. SSE 中断保存部分回复 ===")
    st, d = req("/api/v1/assistant/conversations", {"title": "中断保存验收"}, ha(OWNER_A))
    conv2 = d["data"]["id"]
    payload = {"message": "请写一篇关于人工智能在办公自动化中应用的长篇介绍，越详细越好", "conversation_id": conv2, "stream": True}
    r = urllib.request.Request(BASE + "/api/v1/assistant/chat", data=json.dumps(payload).encode("utf-8"),
                               headers={**ha(OWNER_A), "Content-Type": "application/json"})
    got = 0
    with urllib.request.urlopen(r, timeout=60) as resp:
        for line in resp:
            line = line.decode("utf-8").strip()
            if not line.startswith("data:"):
                continue
            p = json.loads(line[5:].strip())
            if p["type"] == "delta":
                got += 1
                if got >= 3:
                    print(f"  已收到 {got} 个 delta，模拟客户端断开")
                    break
    time.sleep(6)
    st, d = req(f"/api/v1/assistant/conversations/{conv2}", headers=ha(OWNER_A))
    msgs = d["data"]["messages"] if isinstance(d, dict) and d.get("data") else []
    ai = [m for m in msgs if m["role"] == "assistant"]
    print(f"  断开后消息数={len(msgs)}, AI回复数={len(ai)}")
    if ai:
        print(f"  已保存部分内容长度: {len(ai[0]['content'])} 字符（期望>0）")

    print(f"[{time.time()-t0:.0f}s] === 完成 ===")

if __name__ == "__main__":
    main()