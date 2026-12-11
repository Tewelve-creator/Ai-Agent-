"""创建模拟产品报价知识库，供邮件工作流 RAG 测试。"""
from __future__ import annotations

import sys

import httpx

BASE = "http://127.0.0.1:8000/api/v1/rag"

DOCS = [
    (
        "标准版席位年费报价.txt",
        """AI Agent 智能办公系统 · 标准版席位报价（2026）

一、标准版（按席位年费）
- 单价：1,280 元 / 席位 / 年
- 最少购买：5 席
- 包含：邮件 Agent、日程、OA、工作流、RAG 知识库（单库 5GB）
- 不含：多 Agent 协同高级编排、专属模型接入点

二、席位数量折扣（年费）
- 10 席及以下：无额外折扣
- 11～29 席：95 折
- 30 席及以上：88 折（即 30 席套餐适用价）
- 50 席及以上：联系商务单独议价

三、30 席套餐参考价
- 标准版 30 席年费 = 1,280 × 30 × 0.88 = 33,792 元 / 年
- 含首年实施与培训（远程 2 次，每次 2 小时）
- 续费按当年牌价与折扣政策执行

四、交付周期
- 合同签署后 5～10 个工作日开通租户
- 标准版不支持私有化部署；私有化见企业版报价单

五、报价有效期
- 本报价自发出之日起 30 日内有效
- 具体以正式合同及商务确认为准""",
    ),
    (
        "企业版与增购说明.txt",
        """企业版与增购（简表）

企业版：按年订阅 + 实施费，含 SSO、审计日志、专属支持。
增购席位：按当前合同折扣档位叠加，新增席位与存量席位同折扣。
增购模块：Excel Agent、PPT Agent、浏览器 Agent 按模块年费另计。

常见客户问题：
Q：30 席能否先买 20 席再扩 10 席？
A：可以；扩容部分按当时有效折扣档位计费，首年已购席位不 retro 调价。

Q：是否支持月付？
A：标准版仅年付；月付仅试点客户，需商务审批。""",
    ),
    (
        "报价邮件回复话术.txt",
        """报价咨询邮件回复要点

对客户询问「标准版年费」「30 席折扣」时，应明确：
1. 标准版单价 1280 元/席/年
2. 30 席适用 88 折，年费约 33792 元
3. 含远程培训，交付 5～10 工作日
4. 报价 30 天有效，正式以合同为准
5. 如需发票、对公账户信息，转商务同事跟进""",
    ),
]


def main() -> int:
    with httpx.Client(timeout=120.0) as client:
        r = client.post(
            f"{BASE}/knowledge-bases",
            json={
                "name": "产品报价FAQ（模拟）",
                "description": "标准版席位年费、30席折扣、交付周期，供邮件报价工作流 RAG 测试",
                "category": "产品报价",
            },
        )
        r.raise_for_status()
        kb = r.json()["data"]
        kb_id = kb["id"]
        print(f"Created KB: {kb['name']} ({kb_id})")

        for filename, content in DOCS:
            files = {"file": (filename, content.encode("utf-8"), "text/plain")}
            ur = client.post(f"{BASE}/knowledge-bases/{kb_id}/documents", files=files)
            ur.raise_for_status()
            doc = ur.json()["data"]
            print(f"  Uploaded: {filename} -> {doc['id']} ({doc['chunk_count']} chunks)")

        question = "标准版按席位年费报价，以及 30 席折扣"
        sr = client.post(
            f"{BASE}/search",
            json={
                "question": question,
                "knowledge_base_id": kb_id,
                "top_k": 5,
                "search_mode": "hybrid",
            },
        )
        sr.raise_for_status()
        items = sr.json()["data"]["items"]
        print(f"\nTest search: {question!r}")
        print(f"Hits: {len(items)}")
        for h in items[:3]:
            print(f"  [{h['score']}] {h['filename']}: {h['snippet'][:80]}...")

        print(f"\nWorkflow RAG node: knowledge_base_id = {kb_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
