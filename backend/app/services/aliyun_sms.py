"""阿里云号码认证 · 短信下发（Dypnsapi SendSmsVerifyCode）。

验证码由业务侧生成并本地校验；短信通道只负责把验证码发到真实手机号。
优先走标准库 HTTPS RPC（兼容当前 Python 版本）；若已安装官方 SDK 也可选用。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger("app.aliyun_sms")

_VALIDATE_FAIL_RE = re.compile(r"ValidateFail|验证失败", re.I)
_FREQUENCY_FAIL_RE = re.compile(
    r"check\s*frequency\s*failed|frequency.*failed|biz\.FREQUENCY|频率",
    re.I,
)
_MOBILE_INVALID_RE = re.compile(
    r"MOBILE_NUMBER_ILLEGAL|isv\.MOBILE|invalid.*phone|手机号.*(非法|无效)|UNKNOWN\s+UNKNOWN",
    re.I,
)

_API_VERSION = "2017-05-25"
_API_ACTION = "SendSmsVerifyCode"


class AliyunSmsError(RuntimeError):
    """短信发送失败。"""


def is_frequency_error(exc: BaseException | str) -> bool:
    return bool(_FREQUENCY_FAIL_RE.search(str(exc or "")))


def aliyun_sms_configured() -> bool:
    return not missing_aliyun_sms_settings()


def missing_aliyun_sms_settings() -> list[str]:
    s = get_settings()
    missing: list[str] = []
    if not (s.aliyun_access_key_id or "").strip():
        missing.append("ALIYUN_ACCESS_KEY_ID")
    if not (s.aliyun_access_key_secret or "").strip():
        missing.append("ALIYUN_ACCESS_KEY_SECRET")
    if not (s.aliyun_sms_sign_name or "").strip():
        missing.append("ALIYUN_SMS_SIGN_NAME")
    if not (s.aliyun_sms_template_code or "").strip():
        missing.append("ALIYUN_SMS_TEMPLATE_CODE")
    return missing


def sms_sdk_available() -> bool:
    """官方 Tea SDK 是否可用（可选；无 SDK 时走 HTTPS RPC）。"""
    try:
        import alibabacloud_dypnsapi20170525  # noqa: F401
        return True
    except ImportError:
        return False


def clear_client_cache() -> None:
    try:
        _sdk_client.cache_clear()
    except Exception:  # noqa: BLE001
        pass


def _friendly_error(exc: BaseException | str) -> str:
    text = str(exc or "")
    if _FREQUENCY_FAIL_RE.search(text):
        return "请求过于频繁，请等待 1 分钟后再获取验证码"
    if _VALIDATE_FAIL_RE.search(text):
        return "验证码错误或已过期，请使用最新短信中的验证码"
    if _MOBILE_INVALID_RE.search(text):
        return "手机号无效或运营商拒收，请核对后重试"
    # 裸 UNKNOWN 对用户无意义
    if re.fullmatch(r"(UNKNOWN\s*)+", text.strip(), re.I):
        return "短信发送失败，请稍后重试"
    first = text.split("\n", 1)[0].strip()
    if len(first) > 120:
        first = first[:117] + "..."
    return first or "短信服务调用失败"


def build_template_param(*, code: str, valid_seconds: int) -> str:
    """用业务侧验证码填充 .env 模板参数（替换 ##code## / ##min##）。"""
    s = get_settings()
    minutes = max(1, int(valid_seconds) // 60)
    raw = (s.aliyun_sms_template_param or "").strip() or '{"code":"##code##","min":"5"}'
    filled = (
        raw.replace("##code##", str(code).strip())
        .replace("##min##", str(minutes))
        .replace("${code}", str(code).strip())
        .replace("${min}", str(minutes))
    )
    try:
        obj = json.loads(filled)
    except json.JSONDecodeError:
        obj = {"code": str(code).strip(), "min": str(minutes)}
    if not isinstance(obj, dict):
        obj = {"code": str(code).strip(), "min": str(minutes)}
    # 本地校验依赖业务侧生成的码，强制写入，避免残留占位符
    obj["code"] = str(code).strip()
    obj["min"] = str(minutes)
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _percent_encode(value: str) -> str:
    return (
        urllib.parse.quote(str(value), safe="~")
        .replace("+", "%20")
        .replace("*", "%2A")
        .replace("%7E", "~")
    )


def _rpc_sign(params: dict[str, str], access_key_secret: str) -> str:
    sorted_items = sorted((k, v) for k, v in params.items() if v is not None)
    canonicalized = "&".join(f"{_percent_encode(k)}={_percent_encode(v)}" for k, v in sorted_items)
    string_to_sign = f"POST&{_percent_encode('/')}&{_percent_encode(canonicalized)}"
    key = (access_key_secret + "&").encode("utf-8")
    digest = hmac.new(key, string_to_sign.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("utf-8")


def _send_via_https_rpc(
    *,
    phone: str,
    code: str,
    valid_seconds: int,
    interval_seconds: int,
) -> None:
    """不依赖官方 SDK：POP RPC 签名调用 SendSmsVerifyCode。"""
    s = get_settings()
    endpoint = (s.aliyun_sms_endpoint or "dypnsapi.aliyuncs.com").strip()
    host = endpoint.replace("https://", "").replace("http://", "").strip().rstrip("/")
    template_param = build_template_param(code=code, valid_seconds=valid_seconds)
    scheme = (s.aliyun_sms_scheme_name or "").strip() or "默认方案"
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    params: dict[str, str] = {
        "AccessKeyId": s.aliyun_access_key_id.strip(),
        "Action": _API_ACTION,
        "Format": "JSON",
        "SignatureMethod": "HMAC-SHA1",
        "SignatureNonce": str(uuid.uuid4()),
        "SignatureVersion": "1.0",
        "Timestamp": timestamp,
        "Version": _API_VERSION,
        "PhoneNumber": phone,
        "SignName": s.aliyun_sms_sign_name.strip(),
        "TemplateCode": s.aliyun_sms_template_code.strip(),
        "TemplateParam": template_param,
        "SchemeName": scheme,
        "CountryCode": "86",
        "ValidTime": str(int(valid_seconds)),
        "Interval": str(int(interval_seconds)),
        "ReturnVerifyCode": "false",
    }
    params["Signature"] = _rpc_sign(params, s.aliyun_access_key_secret.strip())
    body = urllib.parse.urlencode({k: v for k, v in params.items()}).encode("utf-8")
    url = f"https://{host}/"
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "aioffice-aliyun-sms/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        logger.exception("SendSmsVerifyCode HTTP %s: %s", exc.code, err_body[:300])
        # 尽量解析阿里云错误 JSON
        try:
            payload = json.loads(err_body) if err_body else {}
            msg = payload.get("Message") or payload.get("message") or err_body or str(exc)
            code_flag = payload.get("Code") or payload.get("code") or ""
            raise AliyunSmsError(_friendly_error(f"{code_flag} {msg}".strip())) from exc
        except AliyunSmsError:
            raise
        except Exception:  # noqa: BLE001
            raise AliyunSmsError(_friendly_error(err_body or str(exc))) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("SendSmsVerifyCode RPC failed: %s", exc)
        raise AliyunSmsError(f"短信发送失败：{_friendly_error(exc)}") from exc

    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError as exc:
        raise AliyunSmsError("短信服务返回无法解析的响应") from exc

    code_flag = str(payload.get("Code") or payload.get("code") or "")
    message = str(payload.get("Message") or payload.get("message") or "")
    # 成功一般为 Code=OK；部分网关把业务体再包一层 Model
    if code_flag and code_flag.upper() not in {"OK", "200"}:
        raise AliyunSmsError(_friendly_error(f"{code_flag} {message}".strip() or code_flag))
    model = payload.get("Model") if isinstance(payload.get("Model"), dict) else {}
    model_code = str(model.get("Code") or model.get("code") or "")
    if model_code and model_code.upper() not in {"OK", "200"}:
        model_msg = str(model.get("Message") or model.get("message") or message)
        raise AliyunSmsError(_friendly_error(f"{model_code} {model_msg}".strip()))


@lru_cache
def _sdk_client():
    from alibabacloud_dypnsapi20170525.client import Client as DypnsapiClient
    from alibabacloud_tea_openapi import models as open_api_models

    s = get_settings()
    config = open_api_models.Config(
        access_key_id=s.aliyun_access_key_id.strip(),
        access_key_secret=s.aliyun_access_key_secret.strip(),
    )
    config.endpoint = (s.aliyun_sms_endpoint or "dypnsapi.aliyuncs.com").strip()
    return DypnsapiClient(config)


def _body_code(resp: Any) -> str:
    body = getattr(resp, "body", None) or resp
    return str(getattr(body, "code", "") or "")


def _body_message(resp: Any) -> str:
    body = getattr(resp, "body", None) or resp
    return str(getattr(body, "message", "") or getattr(body, "msg", "") or "")


def _send_via_sdk(
    *,
    phone: str,
    code: str,
    valid_seconds: int,
    interval_seconds: int,
) -> None:
    from alibabacloud_dypnsapi20170525 import models as dypns_models
    from alibabacloud_tea_util import models as util_models

    s = get_settings()
    param = build_template_param(code=code, valid_seconds=valid_seconds)
    scheme = (s.aliyun_sms_scheme_name or "").strip() or "默认方案"
    request = dypns_models.SendSmsVerifyCodeRequest(
        phone_number=phone,
        sign_name=s.aliyun_sms_sign_name.strip(),
        template_code=s.aliyun_sms_template_code.strip(),
        template_param=param,
        scheme_name=scheme,
        country_code="86",
        valid_time=int(valid_seconds),
        interval=int(interval_seconds),
        return_verify_code=False,
    )
    runtime = util_models.RuntimeOptions()
    try:
        resp = _sdk_client().send_sms_verify_code_with_options(request, runtime)
    except Exception as exc:  # noqa: BLE001
        logger.exception("SendSmsVerifyCode SDK failed: %s", exc)
        raise AliyunSmsError(f"短信发送失败：{_friendly_error(exc)}") from exc

    code_flag = _body_code(resp)
    if code_flag and code_flag.upper() not in {"OK", "200"}:
        raw = _body_message(resp) or f"短信发送失败（{code_flag}）"
        raise AliyunSmsError(_friendly_error(RuntimeError(raw)))


def send_sms_verify_code(
    *,
    phone: str,
    code: str,
    valid_seconds: int = 300,
    interval_seconds: int = 60,
) -> None:
    """向真实手机号发送指定验证码（不回显到前端）。"""
    if not aliyun_sms_configured():
        raise AliyunSmsError("阿里云短信未配置")

    if sms_sdk_available():
        try:
            _send_via_sdk(
                phone=phone,
                code=code,
                valid_seconds=valid_seconds,
                interval_seconds=interval_seconds,
            )
            return
        except AliyunSmsError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("SDK path failed, fallback to HTTPS RPC: %s", exc)

    _send_via_https_rpc(
        phone=phone,
        code=code,
        valid_seconds=valid_seconds,
        interval_seconds=interval_seconds,
    )
