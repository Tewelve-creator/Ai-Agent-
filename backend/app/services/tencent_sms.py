"""腾讯云短信 · SendSms（TC3-HMAC-SHA256 签名，标准库实现，无需装 SDK）。

验证码由业务侧生成并本地校验；短信通道只负责把验证码发到真实手机号。
签名算法见：https://cloud.tencent.com/document/product/382/43196
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger("app.tencent_sms")

_SERVICE = "sms"
_HOST = "sms.tencentcloudapi.com"
_ENDPOINT = f"https://{_HOST}/"
_VERSION = "2021-01-11"
_ACTION = "SendSms"

_FREQUENCY_RE = re.compile(
    r"LimitExceeded|RequestLimit|frequency|频率|操作过于频繁|Qps",
    re.I,
)
_PHONE_RE = re.compile(
    r"InvalidParameterValue.PhoneNumber|PhoneNumberIllegal|MOBILE|手机号.*(非法|无效)",
    re.I,
)
_BALANCE_RE = re.compile(
    r"InsufficientBalance|Balance|余额|套餐包|Package",
    re.I,
)
_SIGN_TEMPLATE_RE = re.compile(
    r"SignatureIncorrect|TemplateIncorrect|SignName|TemplateId|签名|模板",
    re.I,
)
_AUTH_RE = re.compile(r"AuthFailure|SecretId|SecretKey|Unauthorized", re.I)


class TencentSmsError(RuntimeError):
    """短信发送失败。"""


def is_frequency_error(exc: BaseException | str) -> bool:
    return bool(_FREQUENCY_RE.search(str(exc or "")))


def tencent_sms_configured() -> bool:
    return not missing_tencent_sms_settings()


def missing_tencent_sms_settings() -> list[str]:
    s = get_settings()
    missing: list[str] = []
    if not (s.tencent_secret_id or "").strip():
        missing.append("TENCENT_SECRET_ID")
    if not (s.tencent_secret_key or "").strip():
        missing.append("TENCENT_SECRET_KEY")
    if not (s.tencent_sms_sdk_app_id or "").strip():
        missing.append("TENCENT_SMS_SDK_APP_ID")
    if not (s.tencent_sms_sign_name or "").strip():
        missing.append("TENCENT_SMS_SIGN_NAME")
    if not (s.tencent_sms_template_id or "").strip():
        missing.append("TENCENT_SMS_TEMPLATE_ID")
    return missing


def clear_client_cache() -> None:
    """无 SDK 客户端缓存；保留接口供配置热更新处调用。"""


def _friendly_error(code: str, message: str) -> str:
    text = f"{code} {message}".strip()
    if _FREQUENCY_RE.search(text):
        return "请求过于频繁，请等待 1 分钟后再获取验证码"
    if _PHONE_RE.search(text):
        return "手机号无效或运营商拒收，请核对后重试"
    if _BALANCE_RE.search(text):
        return "短信套餐包余额不足，请在腾讯云短信控制台充值"
    if _SIGN_TEMPLATE_RE.search(text):
        return "短信签名或模板未审核通过，请检查腾讯云短信控制台"
    if _AUTH_RE.search(text):
        return "腾讯云密钥无效或没有短信权限，请检查 SecretId / SecretKey"
    first = message.strip().split("\n", 1)[0] or code or "短信服务调用失败"
    if len(first) > 120:
        first = first[:117] + "..."
    return first


def build_template_params(*, code: str, valid_seconds: int) -> list[str]:
    """按 .env 模板变量顺序填充验证码；默认只有 {1}=验证码。"""
    s = get_settings()
    minutes = max(1, int(valid_seconds) // 60)
    raw = (s.tencent_sms_template_param or "").strip() or '["##code##"]'
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        items = ["##code##"]
    if not isinstance(items, list) or not items:
        items = ["##code##"]
    params = [
        str(item)
        .replace("##code##", str(code).strip())
        .replace("##min##", str(minutes))
        .replace("${code}", str(code).strip())
        .replace("${min}", str(minutes))
        for item in items
    ]
    # 本地校验依赖业务侧生成的码，确保首参一定是验证码
    params[0] = str(code).strip()
    return params


def _sha256_hex(value: bytes | str) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def _hmac_sha256(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _authorization(*, secret_id: str, secret_key: str, timestamp: int, payload: str) -> str:
    date = datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%d")
    credential_scope = f"{date}/{_SERVICE}/tc3_request"
    canonical_headers = f"content-type:application/json; charset=utf-8\nhost:{_HOST}\n"
    signed_headers = "content-type;host"
    canonical_request = "\n".join(
        [
            "POST",
            "/",
            "",
            canonical_headers,
            signed_headers,
            _sha256_hex(payload),
        ]
    )
    string_to_sign = "\n".join(
        [
            "TC3-HMAC-SHA256",
            str(timestamp),
            credential_scope,
            _sha256_hex(canonical_request),
        ]
    )
    secret_date = _hmac_sha256(("TC3" + secret_key).encode("utf-8"), date)
    secret_service = _hmac_sha256(secret_date, _SERVICE)
    secret_signing = _hmac_sha256(secret_service, "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return (
        f"TC3-HMAC-SHA256 Credential={secret_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )


def _parse_response(raw: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError as exc:
        raise TencentSmsError("短信服务返回无法解析的响应") from exc
    response = payload.get("Response") if isinstance(payload, dict) else None
    if not isinstance(response, dict):
        raise TencentSmsError("短信服务返回格式异常")
    err = response.get("Error")
    if isinstance(err, dict):
        raise TencentSmsError(
            _friendly_error(str(err.get("Code") or ""), str(err.get("Message") or ""))
        )
    return response


def send_sms_verify_code(
    *,
    phone: str,
    code: str,
    valid_seconds: int = 300,
    interval_seconds: int = 60,
) -> None:
    """向真实手机号发送指定验证码（不回显到前端）。"""
    if not tencent_sms_configured():
        raise TencentSmsError("腾讯云短信未配置")

    s = get_settings()
    payload = json.dumps(
        {
            "PhoneNumberSet": [f"+86{phone}"],
            "SmsSdkAppId": s.tencent_sms_sdk_app_id.strip(),
            "SignName": s.tencent_sms_sign_name.strip(),
            "TemplateId": s.tencent_sms_template_id.strip(),
            "TemplateParamSet": build_template_params(
                code=code, valid_seconds=valid_seconds
            ),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    timestamp = int(time.time())
    headers = {
        "Authorization": _authorization(
            secret_id=s.tencent_secret_id.strip(),
            secret_key=s.tencent_secret_key.strip(),
            timestamp=timestamp,
            payload=payload,
        ),
        "Content-Type": "application/json; charset=utf-8",
        "Host": _HOST,
        "X-TC-Action": _ACTION,
        "X-TC-Timestamp": str(timestamp),
        "X-TC-Version": _VERSION,
        "X-TC-Region": (s.tencent_sms_region or "ap-guangzhou").strip(),
    }
    req = urllib.request.Request(
        _ENDPOINT,
        data=payload.encode("utf-8"),
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        logger.warning("SendSms HTTP %s: %s", exc.code, err_body[:300])
        try:
            response = _parse_response(err_body)
            err = response.get("Error") or {}
            raise TencentSmsError(
                _friendly_error(str(err.get("Code") or ""), str(err.get("Message") or ""))
            ) from exc
        except TencentSmsError:
            raise
        except Exception:  # noqa: BLE001
            raise TencentSmsError(f"短信发送失败：{_friendly_error('', err_body or str(exc))}") from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("SendSms failed: %s", exc)
        raise TencentSmsError(f"短信发送失败：{_friendly_error('', str(exc))}") from exc

    response = _parse_response(raw)
    statuses = response.get("SendStatusSet")
    if not isinstance(statuses, list) or not statuses:
        raise TencentSmsError("短信服务未返回发送状态")
    first = statuses[0] if isinstance(statuses[0], dict) else {}
    result_code = str(first.get("Code") or "")
    if result_code and result_code.upper() not in {"OK", "SUCCESS"}:
        raise TencentSmsError(
            _friendly_error(result_code, str(first.get("Message") or ""))
        )
