"""对外统一错误文案，避免泄露内部异常。"""

import logging

from app.services.llm_service import (
    LLMQuotaExceededError,
    LLMRetryableError,
    LLMTimeoutError,
)

logger = logging.getLogger("app.errors")


def public_message(exc: Exception, *, category: str = "generic") -> str:
    logger.exception("[%s] %s", category, exc)
    # LLM 分类错误：额度不足/繁忙/超时给出明确可操作文案
    if isinstance(exc, LLMQuotaExceededError):
        return str(exc)
    if isinstance(exc, LLMRetryableError):
        return "模型服务繁忙或临时限流，请稍后重试"
    if isinstance(exc, LLMTimeoutError):
        return "模型响应超时，请稍后重试"
    messages = {
        "llm": "大模型服务暂时不可用，请稍后重试",
        "storage": "文件存储服务暂时不可用，请稍后重试",
        "upload": "文件上传失败，请稍后重试",
        "docx": "文档生成失败，请稍后重试",
        "ppt": "PPT 生成失败，请稍后重试",
        "generic": "服务暂时不可用，请稍后重试",
    }
    return messages.get(category, messages["generic"])