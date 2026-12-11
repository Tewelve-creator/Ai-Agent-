from datetime import timedelta
from functools import lru_cache
from io import BytesIO

from minio import Minio
from minio.error import S3Error

from app.core.config import settings


@lru_cache
def get_minio_client() -> Minio:
    return Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )


def ensure_bucket() -> None:
    client = get_minio_client()
    bucket = settings.minio_bucket
    try:
        if not client.bucket_exists(bucket):
            client.make_bucket(bucket)
    except S3Error:
        # MinIO may be unavailable during early boot; callers handle errors on upload
        pass


def upload_bytes(
    *,
    object_key: str,
    data: bytes,
    content_type: str = "application/octet-stream",
) -> str:
    ensure_bucket()
    client = get_minio_client()
    client.put_object(
        settings.minio_bucket,
        object_key,
        BytesIO(data),
        length=len(data),
        content_type=content_type,
    )
    return object_key


def download_bytes(object_key: str) -> bytes:
    client = get_minio_client()
    response = client.get_object(settings.minio_bucket, object_key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def delete_object(object_key: str) -> None:
    """删除 MinIO 对象；不存在或失败时静默忽略。"""
    key = (object_key or "").strip()
    if not key:
        return
    try:
        client = get_minio_client()
        client.remove_object(settings.minio_bucket, key)
    except Exception:
        pass


def presigned_url(object_key: str, expires_seconds: int = 3600) -> str:
    """生成带过期时间的临时下载地址（C-04）。

    不返回永久公开 URL：bucket 保持私有，凭签名 URL 限时访问。
    """
    client = get_minio_client()
    try:
        return client.presigned_get_object(
            settings.minio_bucket,
            object_key,
            expires=timedelta(seconds=expires_seconds),
        )
    except Exception as exc:
        raise RuntimeError(f"生成下载链接失败: {exc}") from exc
