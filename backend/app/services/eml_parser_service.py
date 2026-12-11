"""用 eml-parser 解析本地 .eml，抽出主题、正文、附件等，写入现有邮件结构。"""

from __future__ import annotations

import base64
import re
import uuid
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any

from app.schemas.email import AttachmentMeta, EmailCreate
from app.services.minio_storage import minio_storage

INTERNAL_DOMAINS = ("aiagent.com", "company.com")


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._chunks: list[str] = []
        self._skip = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._skip = True
        if tag in {"p", "div", "br", "tr", "li", "h1", "h2", "h3"}:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._chunks.append(data)

    def get_text(self) -> str:
        text = "".join(self._chunks)
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def _html_to_text(html: str) -> str:
    parser = _HTMLTextExtractor()
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:
        return re.sub(r"<[^>]+>", " ", html or "")
    return parser.get_text()


def _human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        result: list[str] = []
        for item in value:
            if isinstance(item, dict):
                email = str(item.get("email") or item.get("address") or "").strip()
                name = str(item.get("name") or "").strip()
                if name and email:
                    result.append(f"{name} <{email}>")
                elif email or name:
                    result.append(email or name)
            elif item:
                result.append(str(item))
        return result
    return [str(value)]


def _header_display(header: dict[str, Any], key: str, fallback: Any = None) -> str:
    raw_headers = header.get("header") or {}
    display = _as_list(raw_headers.get(key))
    if display:
        return "; ".join(display)
    return "; ".join(_as_list(fallback if fallback is not None else header.get(key)))


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            dt = parsedate_to_datetime(value)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
    return datetime.now(timezone.utc)


def _pick_body(bodies: list[dict[str, Any]]) -> str:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    for part in bodies or []:
        content = str(part.get("content") or "").strip()
        if not content:
            continue
        ctype = str(part.get("content_type") or part.get("type") or "").lower()
        if "html" in ctype:
            html_parts.append(content)
        else:
            plain_parts.append(content)
    if plain_parts:
        return "\n\n".join(plain_parts).strip()
    if html_parts:
        return _html_to_text("\n".join(html_parts))
    return ""


def _decode_attachment_raw(raw: Any) -> bytes:
    if raw is None:
        return b""
    if isinstance(raw, bytes):
        try:
            return base64.b64decode(raw, validate=False)
        except Exception:
            return raw
    if isinstance(raw, str):
        try:
            return base64.b64decode(raw)
        except Exception:
            return raw.encode("utf-8", errors="ignore")
    return bytes(raw)


def _safe_filename(name: str) -> str:
    base = re.sub(r"[\\/]+", "_", name or "attachment")
    base = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "_", base).strip("._") or "attachment"
    return base[:120]


def _is_external(sender: str) -> bool:
    m = re.search(r"@([A-Za-z0-9.-]+)", sender or "")
    if not m:
        return True
    domain = m.group(1).lower()
    return not any(domain == d or domain.endswith("." + d) for d in INTERNAL_DOMAINS)


def _parse_with_eml_parser(raw: bytes) -> dict[str, Any]:
    import eml_parser

    parser = eml_parser.EmlParser(include_raw_body=True, include_attachment_data=True)
    return parser.decode_email_bytes(raw)


def _extract_stdlib(raw: bytes) -> dict[str, Any]:
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    subject = str(msg.get("subject") or "").strip() or "(无主题)"
    sender = str(msg.get("from") or "unknown")
    recipients = "; ".join(filter(None, [str(msg.get("to") or "").strip(), str(msg.get("cc") or "").strip()]))
    received_at = _parse_datetime(msg.get("date"))
    plain = ""
    html = ""
    attachments: list[tuple[str, bytes]] = []

    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get_content_disposition() or "")
            filename = part.get_filename()
            ctype = str(part.get_content_type() or "")
            if filename or disp == "attachment":
                payload = part.get_payload(decode=True) or b""
                attachments.append((filename or f"attachment.{ctype.split('/')[-1]}", payload))
                continue
            if ctype == "text/plain" and not plain:
                payload = part.get_payload(decode=True) or b""
                plain = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            elif ctype == "text/html" and not html:
                payload = part.get_payload(decode=True) or b""
                html = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    else:
        payload = msg.get_payload(decode=True) or b""
        text = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
        if msg.get_content_type() == "text/html":
            html = text
        else:
            plain = text

    return {
        "subject": subject,
        "sender": sender,
        "recipients": recipients,
        "received_at": received_at,
        "body": (plain or "").strip() or _html_to_text(html),
        "attachments": attachments,
    }


def parse_eml_bytes(raw: bytes, filename: str = "mail.eml") -> EmailCreate:
    if not raw or not raw.strip():
        raise ValueError("空文件，无法解析")

    std = _extract_stdlib(raw)
    subject = std["subject"]
    sender = std["sender"]
    recipients = std["recipients"]
    received_at = std["received_at"]
    body = std["body"]
    file_parts: list[tuple[str, bytes]] = list(std["attachments"])

    try:
        parsed = _parse_with_eml_parser(raw)
        header = parsed.get("header") or {}
        parsed_subject = str(header.get("subject") or _header_display(header, "subject") or "").strip()
        parsed_sender = _header_display(header, "from", header.get("from"))
        to_text = _header_display(header, "to", header.get("to"))
        cc_text = _header_display(header, "cc", header.get("cc"))
        parsed_recipients = "; ".join([p for p in [to_text, cc_text] if p])
        parsed_body = _pick_body(parsed.get("body") or [])
        parsed_atts: list[tuple[str, bytes]] = []
        for att in parsed.get("attachment") or []:
            name = str(att.get("filename") or att.get("name") or "attachment")
            content = _decode_attachment_raw(att.get("raw"))
            if content:
                parsed_atts.append((name, content))
        if parsed_subject:
            subject = parsed_subject
        if parsed_sender:
            sender = parsed_sender
        if parsed_recipients:
            recipients = parsed_recipients
        if parsed_body:
            body = parsed_body
        if parsed_atts:
            file_parts = parsed_atts
        received_at = _parse_datetime(header.get("date")) or received_at
    except Exception:
        pass

    body = (body or "").strip() or f"（未能提取纯文本正文，来源文件：{filename}）"
    snippet = re.sub(r"\s+", " ", body).strip()[:80]

    batch_id = uuid.uuid4().hex[:12]
    attachment_meta: list[AttachmentMeta] = []
    for index, (name, content) in enumerate(file_parts):
        safe = _safe_filename(name)
        object_key = f"emails/upload/{batch_id}/{index}_{safe}"
        minio_storage.put_bytes(object_key, content)
        attachment_meta.append(
            AttachmentMeta(
                name=name,
                size=_human_size(len(content)),
                path=object_key,
                minio_path=object_key,
            )
        )

    return EmailCreate(
        subject=subject[:500],
        sender=(sender or "unknown")[:255],
        recipients=(recipients or "admin@aiagent.com")[:1000],
        body=body,
        status="unread",
        folder="inbox",
        is_starred=False,
        category="",
        is_external=_is_external(sender),
        snippet=snippet,
        attachment_meta=attachment_meta,
        received_at=received_at,
        source="upload",
    )
