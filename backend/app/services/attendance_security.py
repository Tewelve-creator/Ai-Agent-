"""考勤上传安全：限流读、魔数白名单、device_info 消毒。"""

from __future__ import annotations

import base64
import binascii
import json
from typing import Any

from fastapi import HTTPException, UploadFile

# 与 quality_check 对齐，略留余量
ATTENDANCE_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_UPLOAD_READ_CHUNK = 64 * 1024
_DEVICE_INFO_MAX_CHARS = 2048
_DEVICE_INFO_ALLOWED_KEYS = frozenset(
    {
        "device_model",
        "model",
        "os",
        "app_version",
        "network",
        "battery",
        "client",
        "capture_source",
    }
)

_MAGIC: list[tuple[bytes, str]] = [
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"RIFF", "image/webp"),  # 需再查 WEBP
]


async def read_upload_capped(file: UploadFile, max_bytes: int = ATTENDANCE_MAX_IMAGE_BYTES) -> bytes:
    buf = bytearray()
    while True:
        chunk = await file.read(_UPLOAD_READ_CHUNK)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"图片超过大小限制 {max_bytes // 1024 // 1024}MB",
            )
    return bytes(buf)


def decode_image_base64(raw: str | None, max_bytes: int = ATTENDANCE_MAX_IMAGE_BYTES) -> bytes:
    """小程序开发者工具上 wx.uploadFile 常 file not found，改走 base64 表单。"""
    s = (raw or "").strip()
    if not s:
        raise HTTPException(status_code=400, detail="空图片")
    if "," in s and s.lower().startswith("data:"):
        s = s.split(",", 1)[1].strip()
    # 粗估：base64 长度约 4/3 原文件；超限直接拒，避免解码撑爆内存
    if len(s) > max_bytes * 2:
        raise HTTPException(
            status_code=413,
            detail=f"图片超过大小限制 {max_bytes // 1024 // 1024}MB",
        )
    try:
        data = base64.b64decode(s, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="图片编码无效") from exc
    if not data:
        raise HTTPException(status_code=400, detail="空图片")
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"图片超过大小限制 {max_bytes // 1024 // 1024}MB",
        )
    return data


async def resolve_image_bytes(
    file: UploadFile | None,
    image_base64: str | None,
    *,
    required: bool = True,
) -> bytes | None:
    """优先 multipart file，其次 image_base64（兼容小程序 uploadFile 失效）。"""
    if file is not None:
        raw = await read_upload_capped(file)
        if raw:
            return raw
    if image_base64 and str(image_base64).strip():
        return decode_image_base64(image_base64)
    if required:
        raise HTTPException(status_code=400, detail="请上传人脸图片")
    return None


def assert_image_magic(data: bytes) -> str:
    if not data or len(data) < 12:
        raise HTTPException(status_code=400, detail="无效图片")
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(status_code=400, detail="仅支持 JPEG / PNG / WebP 图片")


def sanitize_device_info(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    if len(raw) > _DEVICE_INFO_MAX_CHARS:
        raise HTTPException(status_code=400, detail="device_info 过长")
    try:
        data = json.loads(raw)
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in data.items():
        key = str(k)[:64]
        if key not in _DEVICE_INFO_ALLOWED_KEYS:
            continue
        if isinstance(v, (str, int, float, bool)) or v is None:
            if isinstance(v, str) and len(v) > 128:
                v = v[:128]
            out[key] = v
        if len(out) >= 8:
            break
    return out


def assert_capture_source(raw: str | None, *, required: bool) -> str:
    """要求声明来自 camera；可被伪造，但提高脚本调用门槛并写入审计。"""
    value = (raw or "").strip().lower()
    if not required:
        return value or ""
    if value != "camera":
        raise HTTPException(
            status_code=400,
            detail="请使用摄像头现场采集（capture_source=camera）",
        )
    return value
