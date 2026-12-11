"""工作流域 → 邮件模块 API。"""

from __future__ import annotations

from typing import Any

from app.agents.orchestrator.http_client import ModuleApiError, api_prefix, request_json


def get_email(email_id: int, *, owner_id: str) -> dict[str, Any]:
    payload = request_json("GET", f"{api_prefix()}/email/{email_id}", owner_id=owner_id)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ModuleApiError("邮件详情返回格式异常")
    return data


def list_inbox_emails(
    *,
    unread_only: bool = True,
    page_size: int = 5,
    account_email: str = "admin@aiagent.com",
    owner_id: str,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "page": 1,
        "page_size": page_size,
        "folder": "inbox",
        "source": "all",
        "account_email": account_email,
    }
    if unread_only:
        params["status"] = "unread"
    payload = request_json("GET", f"{api_prefix()}/email", owner_id=owner_id, params=params)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    items = data.get("items") if isinstance(data, dict) else None
    return list(items) if isinstance(items, list) else []


def extract_email(email_id: int, *, owner_id: str) -> dict[str, Any]:
    return request_json("POST", f"{api_prefix()}/email/{email_id}/extract", owner_id=owner_id)


def reply_email(email_id: int, *, owner_id: str) -> dict[str, Any]:
    return request_json("POST", f"{api_prefix()}/email/{email_id}/reply", owner_id=owner_id)


def archive_email(email_id: int, *, owner_id: str) -> dict[str, Any]:
    payload = request_json(
        "PATCH",
        f"{api_prefix()}/email/{email_id}",
        owner_id=owner_id,
        json_body={"folder": "archived", "status": "archived"},
    )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ModuleApiError("归档返回格式异常")
    return data


def create_sent_draft(
    *,
    subject: str,
    sender: str,
    recipients: str,
    body: str,
    mailbox: str | None = None,
    owner_id: str,
) -> dict[str, Any]:
    payload = request_json(
        "POST",
        f"{api_prefix()}/email",
        owner_id=owner_id,
        json_body={
            "subject": subject,
            "sender": sender,
            "recipients": recipients,
            "body": body,
            "folder": "sent",
            "status": "read",
            "source": "system",
            "mailbox": (mailbox or "admin@aiagent.com").strip() or "admin@aiagent.com",
        },
    )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ModuleApiError("创建发件记录返回格式异常")
    return data


def create_multi_agent_review_draft(
    *,
    subject: str,
    sender: str,
    recipients: str,
    body: str,
    task_id: str,
    source_email_id: int | None = None,
    mailbox: str | None = None,
    owner_id: str,
) -> dict[str, Any]:
    """将多 Agent 协同生成的回复草稿写入邮件「草稿箱」。"""
    marker = (
        "\n\n---\n"
        f"[AI办公·多Agent协同草稿] task_id={task_id}"
        + (f" source_email_id={source_email_id}" if source_email_id is not None else "")
        + "\n请在邮件草稿箱核对正文；可编辑后手动发送。"
    )
    subj = subject.strip() or "多 Agent 协同回复草稿"
    if not subj.startswith("[多Agent草稿]"):
        subj = f"[多Agent草稿] {subj}"

    box = (mailbox or "").strip()
    if not box and source_email_id is not None:
        try:
            detail = get_email(source_email_id, owner_id=owner_id)
            box = str(detail.get("mailbox") or "").strip()
            if not box:
                recipients_raw = str(detail.get("recipients") or "")
                for part in recipients_raw.replace(";", ",").split(","):
                    addr = part.strip()
                    if "<" in addr and ">" in addr:
                        addr = addr.split("<", 1)[1].split(">", 1)[0].strip()
                    if "@" in addr:
                        box = addr
                        break
        except Exception:  # noqa: BLE001
            box = ""
    if not box:
        box = "admin@aiagent.com"

    payload = request_json(
        "POST",
        f"{api_prefix()}/email",
        owner_id=owner_id,
        json_body={
            "subject": subj,
            "sender": sender,
            "recipients": recipients,
            "body": (body or "").rstrip() + marker,
            "folder": "drafts",
            "status": "unread",
            "source": "system",
            "category": "multi_agent_draft",
            "mailbox": box,
            "snippet": "多 Agent 协同生成的回复草稿",
        },
    )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ModuleApiError("创建多 Agent 草稿返回格式异常")
    return data


def create_review_draft(
    *,
    subject: str,
    sender: str,
    recipients: str,
    body: str,
    task_id: str,
    source_email_id: int | None = None,
    mailbox: str | None = None,
    owner_id: str,
    workflow_id: str | None = None,
) -> dict[str, Any]:
    """将待人工审核的回复写入邮件「草稿箱」，供邮件模块待办展示。"""
    marker = (
        "\n\n---\n"
        f"[AI办公·工作流待审核] task_id={task_id}"
        + (f" workflow_id={workflow_id}" if workflow_id else "")
        + (f" source_email_id={source_email_id}" if source_email_id is not None else "")
        + "\n请在邮件草稿箱核对正文；可直接在本页点击「通过 / 驳回」继续流程。"
    )
    subj = subject.strip() or "工作流回复草稿"
    if not subj.startswith("[工作流待审核]"):
        subj = f"[工作流待审核] {subj}"

    box = (mailbox or "").strip()
    if not box and source_email_id is not None:
        try:
            detail = get_email(source_email_id, owner_id=owner_id)
            box = str(detail.get("mailbox") or "").strip()
            if not box:
                # 兼容旧数据：用原邮件收件人第一个地址作为 mailbox
                recipients_raw = str(detail.get("recipients") or "")
                for part in recipients_raw.replace(";", ",").split(","):
                    addr = part.strip()
                    if "<" in addr and ">" in addr:
                        addr = addr.split("<", 1)[1].split(">", 1)[0].strip()
                    if "@" in addr:
                        box = addr
                        break
        except Exception:  # noqa: BLE001
            box = ""
    if not box:
        box = "admin@aiagent.com"

    payload = request_json(
        "POST",
        f"{api_prefix()}/email",
        owner_id=owner_id,
        json_body={
            "subject": subj,
            "sender": sender,
            "recipients": recipients,
            "body": (body or "").rstrip() + marker,
            "folder": "drafts",
            "status": "unread",
            "source": "system",
            "category": "workflow_pending_review",
            "mailbox": box,
            "snippet": "工作流待人工审核的回复草稿",
        },
    )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ModuleApiError("创建审核草稿返回格式异常")
    return data


def mark_review_draft_resolved(
    *,
    email_id: int,
    decision: str,
    draft_body: str,
    task_id: str,
    owner_id: str,
    workflow_id: str | None = None,
    comment: str | None = None,
) -> dict[str, Any] | None:
    """审核完成后更新草稿箱邮件：去掉待审标记，改为已通过/已驳回。"""
    decision_norm = (decision or "").strip().lower()
    approved = decision_norm in {"approve", "approved", "通过", "pass"}
    label = "已通过" if approved else "已驳回"
    category = "workflow_review_approved" if approved else "workflow_review_rejected"
    marker = (
        "\n\n---\n"
        f"[AI办公·工作流{label}] task_id={task_id}"
        + (f" workflow_id={workflow_id}" if workflow_id else "")
        + f" decision={'approve' if approved else 'reject'}"
        + (f" comment={comment.strip()}" if comment and comment.strip() else "")
        + f"\n本草稿已在邮件页{label}，工作流已按审核结果继续。"
    )
    try:
        detail = get_email(int(email_id), owner_id=owner_id)
    except Exception:  # noqa: BLE001
        return None
    subj = str(detail.get("subject") or "工作流回复草稿")
    subj = subj.replace("[工作流待审核]", f"[工作流{label}]").replace("[工作流已通过]", f"[工作流{label}]").replace(
        "[工作流已驳回]", f"[工作流{label}]"
    )
    if not subj.startswith(f"[工作流{label}]"):
        # 去掉旧前缀后再加
        for prefix in ("[工作流待审核] ", "[工作流已通过] ", "[工作流已驳回] "):
            if subj.startswith(prefix):
                subj = subj[len(prefix) :]
                break
        subj = f"[工作流{label}] {subj}"

    payload = request_json(
        "PATCH",
        f"{api_prefix()}/email/{int(email_id)}",
        owner_id=owner_id,
        json_body={
            "subject": subj,
            "body": (draft_body or "").rstrip() + marker,
            "category": category,
            "snippet": f"工作流审核{label}",
            "status": "read",
        },
    )
    data = payload.get("data")
    return data if isinstance(data, dict) else None


def list_draft_emails(
    *,
    page_size: int = 20,
    account_email: str = "admin@aiagent.com",
    keyword: str | None = "[工作流待审核]",
    owner_id: str,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "page": 1,
        "page_size": page_size,
        "folder": "drafts",
        "source": "all",
        "account_email": account_email,
    }
    if keyword:
        params["keyword"] = keyword
    payload = request_json("GET", f"{api_prefix()}/email", owner_id=owner_id, params=params)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    items = data.get("items") if isinstance(data, dict) else None
    return list(items) if isinstance(items, list) else []


def update_email_body(
    *,
    email_id: int,
    body: str,
    owner_id: str,
    snippet: str | None = None,
) -> dict[str, Any] | None:
    """更新草稿正文（三源裁决同步用）。"""
    payload = request_json(
        "PATCH",
        f"{api_prefix()}/email/{int(email_id)}",
        owner_id=owner_id,
        json_body={
            "body": body,
            "snippet": (snippet or body.replace("\n", " ").strip()[:120]),
            "status": "unread",
        },
    )
    data = payload.get("data")
    return data if isinstance(data, dict) else None
