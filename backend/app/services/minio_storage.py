"""MinIO 文件存储（公共基础设施，邮件 + Excel + RAG 共用）。

协作规范：公共文件合并双方能力，禁止互相覆盖业务接口。
- 邮件 Agent（张博洋）：minio_storage.put_bytes / get_bytes / ensure_seed_attachments
- Excel / RAG（王瑞 / 周生栋）：save_file / load_file / get_minio_client（支持 prefix）
"""

from __future__ import annotations

import io
import logging
import socket
import time
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import urllib3
from minio import Minio

from app.core.config import settings

logger = logging.getLogger(__name__)

# 邮件附件本地回退目录
LOCAL_STORAGE_DIR = Path(__file__).resolve().parents[2] / "storage" / "emails"
# Excel / RAG 本地缓存目录（.gitignore 已忽略 backend/storage/）
UPLOAD_DIR = Path("storage/uploads")

MINIO_CONNECT_TIMEOUT = 2.0
MINIO_READ_TIMEOUT = 5.0
MINIO_RETRY_INTERVAL = 10.0

_client_cache: Minio | None = None
_last_minio_fail: float = 0.0


def _minio_reachable() -> bool:
    endpoint = settings.minio_endpoint
    host, _, port_str = endpoint.rpartition(":")
    host = host or endpoint
    try:
        port = int(port_str) if port_str else 9000
    except ValueError:
        port = 9000
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def get_minio_client() -> Minio | None:
    """惰性创建 MinIO 客户端；不可用时返回 None（调用方降级）。"""
    global _client_cache, _last_minio_fail
    if _client_cache is not None:
        return _client_cache
    if time.time() - _last_minio_fail < MINIO_RETRY_INTERVAL:
        return None
    if not _minio_reachable():
        _last_minio_fail = time.time()
        logger.warning("MinIO 端口不可达（%s），将降级本地存储", settings.minio_endpoint)
        return None
    try:
        http_client = urllib3.PoolManager(
            timeout=urllib3.Timeout(connect=MINIO_CONNECT_TIMEOUT, read=MINIO_READ_TIMEOUT),
            retries=urllib3.Retry(total=1, connect=1, read=1, status=1),
        )
        client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
            http_client=http_client,
        )
        if not client.bucket_exists(settings.minio_bucket):
            client.make_bucket(settings.minio_bucket)
        _client_cache = client
        return client
    except Exception as exc:  # noqa: BLE001
        _last_minio_fail = time.time()
        logger.warning("MinIO 不可用，将降级本地存储：%s", exc)
        return None


class MinioStorageService:
    """邮件附件存储：MinIO 优先，失败回退本地 storage/emails。"""

    def __init__(self) -> None:
        self.bucket = settings.minio_bucket
        LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    def put_bytes(self, object_key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        client = get_minio_client()
        if client:
            try:
                client.put_object(
                    self.bucket,
                    object_key,
                    BytesIO(data),
                    length=len(data),
                    content_type=content_type,
                )
                return object_key
            except Exception:
                pass

        local_path = LOCAL_STORAGE_DIR / object_key.replace("/", "_")
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(data)
        return object_key

    def get_bytes(self, object_key: str) -> bytes | None:
        client = get_minio_client()
        if client:
            try:
                response = client.get_object(self.bucket, object_key)
                try:
                    return response.read()
                finally:
                    response.close()
                    response.release_conn()
            except Exception:
                pass

        local_path = LOCAL_STORAGE_DIR / object_key.replace("/", "_")
        if local_path.exists():
            return local_path.read_bytes()
        return None

    def ensure_seed_attachments(self, items: list[dict]) -> None:
        for item in items:
            key = item.get("minio_path") or item.get("path")
            if not key:
                continue
            existing = self.get_bytes(key)
            if existing is not None:
                continue
            name = item.get("name") or key
            content = (
                f"AI Agent Email Attachment Placeholder\n"
                f"filename: {name}\n"
                f"object_key: {key}\n"
            ).encode("utf-8")
            self.put_bytes(key, content, content_type="application/octet-stream")


minio_storage = MinioStorageService()


def save_file(data: bytes, filename: str, prefix: str = "excel") -> dict:
    """保存文件，返回 {file_id, object_name, local_path, stored}。

    stored: "minio"（已同步 MinIO）| "local"（仅本地缓存）。
    prefix: 对象前缀，如 excel / rag。
    """
    file_id = uuid4().hex
    suffix = Path(filename).suffix.lower() or ".bin"
    local_name = f"{file_id}{suffix}"

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    local_path = UPLOAD_DIR / local_name
    local_path.write_bytes(data)

    object_name = f"{prefix}/{local_name}"
    stored = "local"
    client = get_minio_client()
    if client is not None:
        try:
            client.put_object(
                settings.minio_bucket,
                object_name,
                io.BytesIO(data),
                length=len(data),
            )
            stored = "minio"
        except Exception as exc:  # noqa: BLE001
            logger.warning("写入 MinIO 失败，文件保留在本地：%s", exc)

    return {
        "file_id": file_id,
        "object_name": object_name,
        "local_path": str(local_path),
        "stored": stored,
    }


def load_file(file_id: str, prefix: str | None = None) -> Path:
    """按 file_id 获取本地缓存文件路径；本地缺失时从 MinIO 拉取回缓存。"""
    cached = list(UPLOAD_DIR.glob(f"{file_id}.*"))
    if cached:
        return cached[0]

    client = get_minio_client()
    if client is None:
        raise FileNotFoundError(f"文件不存在且 MinIO 不可用: {file_id}")

    prefixes = [prefix] if prefix else ["excel", "rag"]
    objects = []
    for pfx in prefixes:
        objects = list(
            client.list_objects(settings.minio_bucket, prefix=f"{pfx}/{file_id}", recursive=True)
        )
        if objects:
            break
    if not objects:
        raise FileNotFoundError(f"文件中不存在: {file_id}")

    object_name = objects[0].object_name
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    local_path = UPLOAD_DIR / Path(object_name).name
    client.fget_object(settings.minio_bucket, object_name, str(local_path))
    return local_path


def delete_file(file_id: str, object_name: str = "") -> None:
    """删除上传文件的本地缓存和 MinIO 对象。"""
    for local_path in UPLOAD_DIR.glob(f"{file_id}.*"):
        if local_path.is_file():
            local_path.unlink(missing_ok=True)
    if object_name:
        client = get_minio_client()
        if client is not None:
            try:
                client.remove_object(settings.minio_bucket, object_name)
            except Exception as exc:  # noqa: BLE001
                logger.warning("删除 MinIO 对象失败 %s: %s", object_name, exc)
