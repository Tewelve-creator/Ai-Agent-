"""为当前用户准备「邮件 + RAG + Excel」询价协同演示数据。"""
from __future__ import annotations

import io
from typing import Any

import httpx
import pandas as pd

from app.agents.orchestrator.http_client import auth_headers, internal_api_base_url

INQUIRY_DEMO_TASK = (
    "理解客户询价邮件诉求，检索产品报价与交付条款知识，"
    "再对照销售表格核对库存/区域业绩是否支持承诺，"
    "最后输出：可对外回复草稿 + 内部风险提示三条。"
)

INQUIRY_EMAIL_BODY = """王经理您好，

我司计划采购 AI 办公系统标准版约 30 个席位，想确认：
1）当前标准版按席位年费报价及 30 席折扣；
2）合同签署后交付开通周期；
3）华东区域是否有足够实施与培训资源支持本月内上线。

请回复正式报价单与可承诺的交付时间。谢谢！

顺祝商祺
深圳星河科技有限公司
采购部 李婷
"""

PRICING_DOCS = [
    (
        "标准版席位年费报价.txt",
        """AI Agent 智能办公系统 · 标准版席位报价（2026）

标准版单价：1,280 元 / 席位 / 年；最少 5 席。
30 席及以上适用 88 折，参考年费约 33,792 元 / 年。
合同签署后 5～10 个工作日开通租户；报价 30 日内有效。""",
    ),
    (
        "交付与服务条款.txt",
        """交付与服务条款（摘录）

1. 标准版含远程实施培训 2 次，每次 2 小时。
2. 华东区域为优先交付区域，但具体排期以商务确认为准。
3. 客户承诺的「本月内上线」需结合实施资源与客户材料准备情况评估。""",
    ),
]


def _ensure_pricing_kb(client: httpx.Client, headers: dict[str, str]) -> str:
    listed = client.get("/api/v1/rag/knowledge-bases", headers=headers)
    if listed.status_code == 200:
        items = (listed.json().get("data") or {}).get("items") or []
        for kb in items:
            name = str(kb.get("name") or "")
            if "报价" in name or "pricing" in name.lower():
                return str(kb["id"])

    created = client.post(
        "/api/v1/rag/knowledge-bases",
        headers=headers,
        json={
            "name": "产品报价FAQ（模拟）",
            "description": "标准版报价、交付条款，供询价协同演示",
            "category": "产品报价",
        },
    )
    if created.status_code >= 400:
        raise RuntimeError(f"创建知识库失败：{created.text[:200]}")
    kb_id = str(created.json()["data"]["id"])
    for filename, content in PRICING_DOCS:
        client.post(
            f"/api/v1/rag/knowledge-bases/{kb_id}/documents",
            headers=headers,
            files={"file": (filename, content.encode("utf-8"), "text/plain")},
        )
    return kb_id


def seed_inquiry_demo(*, owner_id: str, mailbox: str) -> dict[str, Any]:
    """在当前 owner 下创建询价邮件、报价知识库、销售库存表。"""
    mailbox = (mailbox or "admin@aiagent.com").strip().lower()
    headers = auth_headers(owner_id)

    # 该函数在线程池中运行。通过真实 HTTP 回到 Uvicorn 主事件循环，避免
    # TestClient 新建事件循环后复用全局 asyncpg 连接池。
    with httpx.Client(base_url=internal_api_base_url(), timeout=120.0) as client:
        kb_id = _ensure_pricing_kb(client, headers)

        email_res = client.post(
            "/api/v1/email",
            headers=headers,
            json={
                "subject": "【询价】标准版30席报价与交付周期咨询",
                "sender": "采购部 李婷 <liting@xinghe-tech.com>",
                "recipients": mailbox,
                "body": INQUIRY_EMAIL_BODY,
                "folder": "inbox",
                "status": "unread",
                "category": "询价",
                "is_external": True,
                "source": "upload",
                "mailbox": mailbox,
                "snippet": "客户咨询标准版30席报价、折扣与交付周期",
            },
        )
        if email_res.status_code >= 400:
            raise RuntimeError(f"创建询价邮件失败：{email_res.text[:200]}")
        email_id = int(email_res.json()["data"]["id"])

        df = pd.DataFrame(
            {
                "区域": ["华东", "华南", "华北", "西南", "华东"],
                "产品": ["标准版", "专业版", "标准版", "专业版", "企业版"],
                "销售额": [128000, 256000, 98000, 186000, 420000],
                "可售库存_席": [18, 42, 25, 30, 12],
                "本月已签约_席": [12, 8, 6, 5, 3],
                "月份": ["2026-08"] * 5,
            }
        )
        buf = io.BytesIO()
        df.to_excel(buf, index=False, sheet_name="销售与库存")
        buf.seek(0)
        upload = client.post(
            "/api/v1/excel/upload",
            headers=headers,
            files={
                "file": (
                    "销售库存_202608.xlsx",
                    buf.read(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        if upload.status_code >= 400:
            raise RuntimeError(f"上传销售表失败：{upload.text[:200]}")
        file_id = str((upload.json().get("data") or {}).get("file_id") or "")

    return {
        "task": INQUIRY_DEMO_TASK,
        "file_id": file_id,
        "email_id": email_id,
        "knowledge_base_id": kb_id,
        "mailbox": mailbox,
    }
