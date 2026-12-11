"""可直接运行的协作文档 WebSocket 冒烟检查（需后端已监听 8000）。"""
import asyncio
import json

import requests
import websockets


BASE = "http://127.0.0.1:8000/api/v1"


async def main():
    auth = requests.post(f"{BASE}/auth/ticket", timeout=10).json()["data"]
    headers = {"X-Owner-Id": auth["owner_id"], "X-Owner-Ticket": auth["ticket"]}
    space = requests.post(f"{BASE}/collaboration", headers=headers, json={
        "name": "Realtime smoke", "description": "", "display_name": "Smoke",
    }, timeout=10).json()
    document = requests.post(f"{BASE}/collaboration/{space['id']}/documents", headers=headers,
        json={"title": "Live", "content": "seed"}, timeout=10).json()
    query = f"?owner_id={auth['owner_id']}&ticket={auth['ticket']}&display_name=Smoke"
    uri = f"ws://127.0.0.1:8000/api/v1/collaboration/{space['id']}/documents/{document['id']}/ws{query}"
    async with websockets.connect(uri) as first:
        welcome = json.loads(await first.recv())
        assert welcome["type"] == "welcome" and welcome["bootstrap"]
        await first.send(json.dumps({"type": "state"}))
        await first.send(b"first-state")
        async with websockets.connect(uri) as second:
            welcome = json.loads(await second.recv())
            assert welcome["type"] == "welcome" and not welcome["bootstrap"]
            async def receive_binary(socket, expected):
                for _ in range(5):
                    value = await socket.recv()
                    if value == expected:
                        return
                raise AssertionError(f"did not receive {expected!r}")

            await receive_binary(second, b"first-state")
            await first.send(b"live-update")
            await receive_binary(second, b"live-update")
    print("websocket-realtime-ok")


if __name__ == "__main__":
    asyncio.run(main())
