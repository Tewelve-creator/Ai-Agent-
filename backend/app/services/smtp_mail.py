"""SMTP 发信（QQ 邮箱等）"""

from __future__ import annotations

import asyncio
import re
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.core.config import get_settings

_PLACEHOLDER_PATTERNS = (
    r"^test@",
    r"^你的",
    r"CHANGE_ME",
    r"example\.com$",
    r"^qq\.com$",
)
_PLACEHOLDER_PASSWORDS = frozenset(
    {"test", "password", "123456", "qq邮箱授权码", "change_me", "change_me_strong_redis_password"}
)


def _looks_like_placeholder(value: str) -> bool:
    text = (value or "").strip()
    if not text:
        return True
    lowered = text.lower()
    if lowered in _PLACEHOLDER_PASSWORDS:
        return True
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in _PLACEHOLDER_PATTERNS)


def smtp_configured() -> bool:
    settings = get_settings()
    fields = (
        settings.smtp_host,
        settings.smtp_user,
        settings.smtp_password,
        settings.smtp_from,
    )
    if not all(fields):
        return False
    if any(_looks_like_placeholder(v) for v in (settings.smtp_user, settings.smtp_password, settings.smtp_from)):
        return False
    return True


def format_smtp_error(exc: Exception) -> str:
    message = str(exc).strip() or exc.__class__.__name__
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return (
            "SMTP 登录失败：请确认 SMTP_USER / SMTP_FROM 为完整 QQ 邮箱，"
            "SMTP_PASSWORD 为 QQ 邮箱授权码（不是 QQ 登录密码）。"
            f" 原始错误：{message}"
        )
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return (
            "SMTP 连接被服务器关闭：通常是邮箱或授权码错误，或未在 QQ 邮箱开启 SMTP。"
            " 请到 mail.qq.com → 设置 → 账号与安全 → 开启 SMTP 并重新生成授权码。"
            f" 原始错误：{message}"
        )
    if isinstance(exc, (TimeoutError, OSError)) and "timed out" in message.lower():
        return f"SMTP 连接超时，请检查网络或 SMTP_HOST / SMTP_PORT。原始错误：{message}"
    return message


def test_smtp_login() -> None:
    """尝试 SMTP 登录，用于健康检查。"""
    settings = get_settings()
    if not smtp_configured():
        raise RuntimeError("SMTP 未配置或仍为示例占位值")
    host = settings.smtp_host
    port = int(settings.smtp_port)
    user = settings.smtp_user
    password = settings.smtp_password
    timeout = 30
    context = ssl.create_default_context()
    try:
        context.set_ciphers("DEFAULT")
    except ssl.SSLError:
        pass
    if settings.smtp_use_ssl or port == 465:
        with smtplib.SMTP_SSL(host, port, context=context, timeout=timeout) as server:
            server.login(user, password)
        return
    with smtplib.SMTP(host, port, timeout=timeout) as server:
        server.ehlo()
        server.starttls(context=context)
        server.ehlo()
        server.login(user, password)


def _send_sync(*, to_email: str, subject: str, text_body: str, html_body: str | None = None) -> None:
    settings = get_settings()
    if not smtp_configured():
        raise RuntimeError(
            "SMTP 未配置。请在项目根目录 .env 填写真实 QQ 邮箱："
            "SMTP_USER、SMTP_FROM（完整邮箱）、SMTP_PASSWORD（授权码，非 QQ 密码）。"
        )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from
    msg["To"] = to_email
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    if html_body:
        msg.attach(MIMEText(html_body, "html", "utf-8"))

    host = settings.smtp_host
    port = int(settings.smtp_port)
    user = settings.smtp_user
    password = settings.smtp_password
    timeout = 30

    # 阿里云企业邮等在部分 Python 版本需放宽 cipher，否则 SSL 握手失败
    context = ssl.create_default_context()
    try:
        context.set_ciphers("DEFAULT")
    except ssl.SSLError:
        pass

    try:
        if settings.smtp_use_ssl or port == 465:
            with smtplib.SMTP_SSL(host, port, context=context, timeout=timeout) as server:
                server.login(user, password)
                server.sendmail(settings.smtp_from, [to_email], msg.as_string())
        else:
            with smtplib.SMTP(host, port, timeout=timeout) as server:
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
                server.login(user, password)
                server.sendmail(settings.smtp_from, [to_email], msg.as_string())
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(format_smtp_error(exc)) from exc


async def send_email(*, to_email: str, subject: str, text_body: str, html_body: str | None = None) -> None:
    await asyncio.to_thread(
        _send_sync,
        to_email=to_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )


async def send_login_code_email(*, to_email: str, code: str, expire_minutes: int = 5) -> None:
    subject = f"【智能办公系统】登录验证码 {code}"
    text_body = (
        f"您的登录验证码是：{code}\n\n"
        f"有效期 {expire_minutes} 分钟，请勿泄露给他人。\n"
        f"如非本人操作，请忽略本邮件。"
    )
    html_body = f"""
    <div style="font-family:Segoe UI,Microsoft YaHei,sans-serif;line-height:1.6;color:#0f172a">
      <p>您好，</p>
      <p>您的登录验证码是：</p>
      <p style="font-size:28px;font-weight:700;letter-spacing:6px;color:#0f766e">{code}</p>
      <p>有效期 <b>{expire_minutes}</b> 分钟，请勿泄露给他人。</p>
      <p style="color:#64748b;font-size:13px">如非本人操作，请忽略本邮件。</p>
    </div>
    """
    await send_email(to_email=to_email, subject=subject, text_body=text_body, html_body=html_body)
