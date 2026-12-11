"""准备「邮件 + RAG + Excel」综合询价演示数据，并跑通多 Agent 协同。

用法（后端已启动）：
  cd backend
  python scripts/seed_inquiry_combo_demo.py
  python scripts/seed_inquiry_combo_demo.py --mailbox 2276779761@qq.com
"""
from __future__ import annotations

import argparse
import io
import sys
from uuid import uuid4

import pandas as pd
from fastapi.testclient import TestClient

from app.agents.orchestrator.graph import run_multi_agent_task
from app.core.owner_ticket import issue_owner_ticket
from app.main import app

INQUIRY_TASK = (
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


def _headers(owner_id: str) -> dict[str, str]:
    ticket, _ = issue_owner_ticket(owner_id)
    return {"X-Owner-Id": owner_id, "X-Owner-Ticket": ticket}


def _ensure_pricing_kb(client: TestClient, headers: dict[str, str]) -> str:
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
    created.raise_for_status()
    kb_id = str(created.json()["data"]["id"])
    for filename, content in PRICING_DOCS:
        client.post(
            f"/api/v1/rag/knowledge-bases/{kb_id}/documents",
            headers=headers,
            files={"file": (filename, content.encode("utf-8"), "text/plain")},
        )
    return kb_id


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mailbox",
        default="admin@aiagent.com",
        help="与前端登录邮箱一致，询价邮件将写入该 mailbox",
    )
    args = parser.parse_args()
    mailbox = (args.mailbox or "admin@aiagent.com").strip().lower()

    owner_id = str(uuid4())
    headers = _headers(owner_id)

    with TestClient(app, raise_server_exceptions=False) as client:
        kb_id = _ensure_pricing_kb(client, headers)
        print(f"Knowledge base: {kb_id}")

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
            print(f"Create email failed: {email_res.status_code} {email_res.text[:400]}")
            return 1
        email_id = int(email_res.json()["data"]["id"])
        print(f"Inquiry email: id={email_id}, mailbox={mailbox}")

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
            print(f"Upload excel failed: {upload.status_code} {upload.text[:400]}")
            return 1
        file_id = str((upload.json().get("data") or {}).get("file_id") or "")
        print(f"Sales excel: file_id={file_id}")

    result = run_multi_agent_task(
        INQUIRY_TASK,
        owner_id=owner_id,
        file_id=file_id,
        email_id=email_id,
    )
    output = result.get("output") or {}
    print("\n=== Multi-Agent run ===")
    print(f"task_id: {result.get('task_id')}")
    print(f"agents: {[a.get('name') for a in output.get('selected_agents') or []]}")
    print("\n--- summary ---\n")
    print(output.get("summary") or "")

    print("\n=== 多 Agent 页面填写 ===")
    print(f"任务：\n{INQUIRY_TASK}")
    print(f"\nfile_id: {file_id}")
    print(f"email_id（可选）: {email_id}")
    print(f"\n注意：演示数据 owner 为 {owner_id}")
    print("若页面与脚本不是同一登录会话，请用当前账号重新导入邮件/上传表格，或把 mailbox 设为当前登录邮箱后重跑本脚本。")
    print(f"建议命令：python scripts/seed_inquiry_combo_demo.py --mailbox {mailbox}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
