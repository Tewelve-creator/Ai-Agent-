"""上传示例销售表并跑多 Agent 任务，生成真实 PPT。"""
from __future__ import annotations

import io
import sys
from uuid import uuid4

import pandas as pd
from fastapi.testclient import TestClient

from app.agents.orchestrator.graph import run_multi_agent_task
from app.core.owner_ticket import issue_owner_ticket
from app.main import app


def main() -> int:
    owner_id = str(uuid4())
    ticket, _ = issue_owner_ticket(owner_id)
    headers = {"X-Owner-Id": owner_id, "X-Owner-Ticket": ticket}

    df = pd.DataFrame(
        {
            "区域": ["华东", "华南", "华北", "西南", "华东"],
            "产品": ["标准版", "专业版", "标准版", "专业版", "企业版"],
            "销售额": [128000, 256000, 98000, 186000, 420000],
            "席位数": [30, 45, 12, 28, 80],
            "月份": ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05"],
        }
    )
    buf = io.BytesIO()
    df.to_excel(buf, index=False, sheet_name="销售数据")
    buf.seek(0)

    with TestClient(app, raise_server_exceptions=False) as client:
        upload = client.post(
            "/api/v1/excel/upload",
            headers=headers,
            files={"file": ("销售数据_2026Q1.xlsx", buf.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        if upload.status_code >= 400:
            print(f"Upload failed: {upload.status_code} {upload.text[:500]}")
            return 1
        upload_data = upload.json().get("data") or {}
        file_id = upload_data.get("file_id")
        print(f"Uploaded Excel: file_id={file_id}, sheets={upload_data.get('sheet_names')}")

        task = "根据销售表格数据生成汇报 PPT"
        result = run_multi_agent_task(
            task,
            owner_id=owner_id,
            file_id=file_id,
        )

    print(f"\nTask ID: {result.get('task_id')}")
    print(f"Status: {result.get('status')}")
    output = result.get("output") or {}
    print(f"Summary: {output.get('summary')}")
    print(f"Selected agents: {[a.get('name') for a in output.get('selected_agents') or []]}")

    ppt_log = [
        item
        for item in (output.get("logs") or [])
        if item.get("agent") == "ppt_agent" and item.get("level") == "success"
    ]
    if ppt_log:
        print(f"PPT log: {ppt_log[-1].get('message')}")

    for item in output.get("expected_outputs") or []:
        if item.get("kind") == "pptx":
            print(f"Expected output: {item.get('name')} ({item.get('status')})")

    artifacts = result.get("artifacts") or []
    if artifacts:
        print("\nArtifacts:")
        for a in artifacts:
            print(f"  - {a.get('name')}: {a.get('url')}")

    # 从日志里找下载链接
    for item in output.get("logs") or []:
        msg = str(item.get("message") or "")
        if "ppt_agent" in str(item.get("agent") or "") and "下载" in msg:
            print(f"\nDownload hint from log: {msg}")

    print(f"\nUse in Multi-Agent UI:")
    print(f"  task: {task}")
    print(f"  file_id: {file_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
