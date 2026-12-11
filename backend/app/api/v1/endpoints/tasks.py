"""任务提取与任务中心 API。

- GET    /assistant/tasks            当前会话任务列表
- POST   /assistant/tasks            手动添加任务
- POST   /assistant/tasks/extract    从会话消息中提取任务（正则优先，不足时再 LLM）
- PATCH  /assistant/tasks/{id}       更新任务（done / 字段）
- DELETE /assistant/tasks/{id}       删除任务
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_owner_id
from app.db.session import get_db
from app.models.assistant import Conversation, Message, Task
from app.services import llm_service
from app.utils.errors import public_message

logger = logging.getLogger("assistant.tasks")

router = APIRouter(prefix="/assistant/tasks", tags=["assistant-tasks"])

MAX_TASKS_PER_CONVERSATION = 20
EXTRACT_TIMEOUT_SECONDS = 12
LLM_EXTRACT_MIN_REGEX_HITS = 2

TASK_KEYWORDS = [
    "待办", "完成", "跟进", "提交", "确认", "安排", "修复", "实现",
    "完善", "输出", "制定", "筹备", "整理", "优化", "准备", "联系",
]

# 问候语/寒暄/系统提示等明显非任务行开头
NON_TASK_PREFIXES = ("你好", "您好", "嗨", "哈喽", "hello", "hi", "我是", "你可以")

EXTRACT_PROMPT = """你是任务提取助手。从给定的对话内容中提取需要跟进或完成的任务（待办事项）。

要求：
1. 只提取明确的任务/待办（通常动词开头：完成、跟进、提交、确认、安排、修复、实现、完善、输出、制定、筹备、整理、优化、准备、联系等）
2. 不要提取纯陈述句、背景介绍、问题、寒暄、总结
3. 输出 JSON 数组，最多 6 条，每项格式：
   {"text": "任务描述（简洁，不超过30字）", "team": "负责团队（对话中明确提到才填，否则\"待分配\"）", "owner": "负责人（对话中明确提到才填，否则\"待分配\"）", "due": "截止时间（对话中明确提到才填，如\"5/28\"\"本周五\"，否则\"待定\"）"}
4. 没有任务时输出 []
5. 只输出 JSON，不要任何其他文字"""


class TaskCreate(BaseModel):
    conversation_id: str
    text: str = Field(min_length=1, max_length=200)
    team: str = ""
    owner: str = ""
    due: str = ""


class TaskUpdate(BaseModel):
    done: bool | None = None
    text: str | None = None
    team: str | None = None
    owner: str | None = None
    due: str | None = None


def _task_to_dict(t: Task) -> dict:
    return {
        "id": t.id,
        "conversation_id": t.conversation_id,
        "text": t.text,
        "team": t.team,
        "owner": t.owner,
        "due": t.due,
        "done": t.done,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


def _fallback_extract(text: str) -> list[dict]:
    """正则降级提取：LLM 不可用时沿用规则提取。"""
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    tasks: list[dict] = []
    for line in lines:
        m = re.match(r"^[-*•\d.、]+\s*(.+)$", line)
        content = (m.group(1) if m else line).replace("**", "").strip()
        if not content or content.startswith(NON_TASK_PREFIXES):
            continue
        # 有列表符号的短行，或含任务关键词的行（无论是否有符号）
        is_task = (m is not None and 4 < len(content) < 60) or any(
            kw in content for kw in TASK_KEYWORDS
        )
        if not is_task:
            continue
        if len(tasks) >= 6:
            break
        tasks.append(
            {
                "text": content[:24] + ("…" if len(content) > 24 else ""),
                "team": "待分配",
                "owner": "待分配",
                "due": "待定",
            }
        )
    return tasks


async def _llm_extract(text: str) -> list[dict]:
    """LLM 结构化提取任务，失败/超时抛异常由调用方降级。"""
    reply = await asyncio.wait_for(
        llm_service.chat_once(
            [{"role": "user", "content": f"对话内容：\n{text[:6000]}\n\n请提取任务。"}],
            system=EXTRACT_PROMPT,
        ),
        timeout=EXTRACT_TIMEOUT_SECONDS,
    )
    reply = reply.strip()
    if reply.startswith("```"):
        reply = re.sub(r"^```(?:json)?\s*|\s*```$", "", reply)
    start = reply.find("[")
    end = reply.rfind("]")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("LLM 未返回 JSON 数组")
    data = json.loads(reply[start : end + 1])
    if not isinstance(data, list):
        raise ValueError("LLM 返回非数组")
    result = []
    for item in data[:6]:
        if not isinstance(item, dict) or not item.get("text"):
            continue
        result.append(
            {
                "text": str(item["text"])[:200],
                "team": str(item.get("team") or "待分配")[:64],
                "owner": str(item.get("owner") or "待分配")[:64],
                "due": str(item.get("due") or "待定")[:64],
            }
        )
    return result


@dataclass
class _CompletionContext:
    """会话内用于判定任务是否已完成的证据。"""

    assistant_text: str = ""
    artifact_blob: str = ""
    user_uploaded: bool = False
    last_assistant_len: int = 0
    last_assistant_stopped: bool = True
    signals: set[str] = field(default_factory=set)


def _parse_artifact_names(raw: str) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    names: list[str] = []
    for item in data:
        if isinstance(item, dict):
            name = item.get("name") or item.get("filename") or ""
            if name:
                names.append(str(name))
    return names


async def _build_completion_context(db: AsyncSession, conversation_id: str) -> _CompletionContext:
    result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(40)
    )
    rows = list(result.scalars().all())
    ctx = _CompletionContext()
    assistant_chunks: list[str] = []
    artifact_names: list[str] = []

    for m in rows:
        if m.role == "user" and (m.file_ids or "").strip():
            ctx.user_uploaded = True
        if m.role != "assistant":
            continue
        stopped = bool(getattr(m, "stopped", False))
        content = (m.content or "").strip()
        if ctx.last_assistant_len == 0:
            ctx.last_assistant_len = len(content)
            ctx.last_assistant_stopped = stopped
        if not stopped and content:
            assistant_chunks.append(content)
        artifact_names.extend(_parse_artifact_names(m.artifacts or ""))

    assistant_chunks.reverse()
    ctx.assistant_text = "\n".join(assistant_chunks[-5:])
    ctx.artifact_blob = " ".join(artifact_names)
    blob = f"{ctx.assistant_text}\n{ctx.artifact_blob}".lower()

    if "ppt_" in blob or ".pptx" in blob:
        ctx.signals.add("ppt")
    if "docx_" in blob or ".docx" in blob:
        ctx.signals.add("docx")
    if any(k in blob for k in ("核心摘要", "关键要点", "分析结果", "数据洞察", "结构化摘要")):
        ctx.signals.add("analysis")
    if any(k in blob for k in ("会议主题", "讨论要点", "待办事项", "核心结论")):
        ctx.signals.add("summary")
    if any(k in blob for k in ("译文", "翻译如下", "translation")):
        ctx.signals.add("translate")
    if any(k in blob for k in ("参考资料", "知识库", "检索到")):
        ctx.signals.add("rag")
    if ctx.user_uploaded and len(ctx.assistant_text) > 120 and not ctx.last_assistant_stopped:
        ctx.signals.add("file_handled")
    return ctx


def _task_completed_by_context(task_text: str, ctx: _CompletionContext) -> bool:
    """根据会话证据判断任务是否已完成（启发式，避免空回复/中断误判）。"""
    text = (task_text or "").strip()
    if not text:
        return False
    if ctx.last_assistant_stopped and ctx.last_assistant_len < 80:
        return False

    t = text.lower()
    blob = ctx.assistant_text.lower()
    arts = ctx.artifact_blob.lower()

    if any(k in text for k in ("ppt", "幻灯片", "演示", "课件")):
        return "ppt" in ctx.signals or "ppt_" in arts or ".pptx" in arts

    if any(k in text for k in ("文档", "摘要", "分析", "理解", "解读", "要点", "洞察")):
        if "docx" in ctx.signals or "analysis" in ctx.signals:
            return True
        if len(ctx.assistant_text) > 180 and any(k in blob for k in ("摘要", "要点", "分析", "洞察", "核心")):
            return True

    if "翻译" in text:
        return "translate" in ctx.signals or (len(ctx.assistant_text) > 60 and not ctx.last_assistant_stopped)

    if any(k in text for k in ("总结", "纪要", "待办", "会议")):
        return "summary" in ctx.signals

    if any(k in text for k in ("知识库", "制度", "政策", "规范", "检索")):
        return "rag" in ctx.signals or ("检索" in blob and len(ctx.assistant_text) > 80)

    if "上传" in text and ctx.user_uploaded:
        if any(k in text for k in ("制度", "政策", "规范", "文档", "文件")):
            return "file_handled" in ctx.signals or "analysis" in ctx.signals

    if any(k in text[:8] for k in ("输出", "完成", "生成", "整理", "制定", "筹备")):
        if ctx.last_assistant_stopped:
            return False
        if "docx" in ctx.signals or "ppt" in ctx.signals:
            return True
        if len(ctx.assistant_text) > 220:
            overlap = sum(1 for ch in text if ch in ctx.assistant_text)
            return overlap >= min(6, max(3, len(text) // 6))
    return False


async def _auto_complete_tasks(
    db: AsyncSession, conversation_id: str, owner_id: str
) -> list[Task]:
    """将会话内已有证据表明已完成的任务自动勾选。"""
    ctx = await _build_completion_context(db, conversation_id)
    result = await db.execute(
        select(Task).where(
            Task.conversation_id == conversation_id,
            Task.owner_id == owner_id,
            Task.done.is_(False),
        )
    )
    updated: list[Task] = []
    for task in result.scalars().all():
        if _task_completed_by_context(task.text, ctx):
            task.done = True
            updated.append(task)
    if updated:
        await db.commit()
        for t in updated:
            await db.refresh(t)
    return updated


async def _load_conversation_messages(
    db: AsyncSession, conversation_id: str, owner_id: str
) -> Conversation:
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.owner_id == owner_id
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="会话不存在")
    return conv


async def _load_messages(db: AsyncSession, conversation_id: str) -> str:
    """拼接最近消息纯文本（不带 role 前缀，避免污染正则降级提取）。

    与 ConversationMemory.prepare 对齐：跳过已停止生成的助手回复，避免截断内容进 LLM。
    """
    result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(40)
    )
    rows = list(result.scalars().all())
    # 倒序取出后过滤，再取最近约 20 条有效消息
    kept: list[str] = []
    for m in rows:
        if m.role == "assistant" and bool(getattr(m, "stopped", False)):
            continue
        text = (m.content or "").strip()
        if not text:
            continue
        kept.append(m.content)
        if len(kept) >= 20:
            break
    return "\n".join(reversed(kept))


async def _list_conversation_tasks(
    db: AsyncSession, conversation_id: str, owner_id: str
) -> list[dict]:
    result = await db.execute(
        select(Task)
        .where(Task.conversation_id == conversation_id, Task.owner_id == owner_id)
        .order_by(Task.created_at)
    )
    return [_task_to_dict(t) for t in result.scalars().all()]


async def _persist_new_tasks(
    db: AsyncSession,
    conversation_id: str,
    owner_id: str,
    extracted: list[dict],
) -> int:
    """幂等写入新任务，返回本次新增条数。"""
    if not extracted:
        return 0
    result = await db.execute(
        select(Task).where(
            Task.conversation_id == conversation_id,
            Task.owner_id == owner_id,
        )
    )
    existing = {t.text for t in result.scalars().all()}
    created = 0
    for item in extracted:
        if item["text"] in existing:
            continue
        db.add(
            Task(
                conversation_id=conversation_id,
                owner_id=owner_id,
                text=item["text"],
                team=item["team"],
                owner=item["owner"],
                due=item["due"],
            )
        )
        existing.add(item["text"])
        created += 1
    if created:
        await db.commit()
    return created


@router.get("")
async def list_tasks(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    try:
        await _load_conversation_messages(db, conversation_id, owner_id)
    except HTTPException:
        # 会话不存在或无权限时返回空列表，不阻断前端
        return {"code": 0, "message": "ok", "data": []}
    result = await db.execute(
        select(Task)
        .where(
            Task.conversation_id == conversation_id,
            Task.owner_id == owner_id,
        )
        .order_by(Task.created_at)
    )
    return {
        "code": 0,
        "message": "ok",
        "data": [_task_to_dict(t) for t in result.scalars().all()],
    }


@router.post("")
async def create_task(
    body: TaskCreate,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    await _load_conversation_messages(db, body.conversation_id, owner_id)
    result = await db.execute(
        select(Task).where(
            Task.conversation_id == body.conversation_id,
            Task.owner_id == owner_id,
        )
    )
    if len(result.scalars().all()) >= MAX_TASKS_PER_CONVERSATION:
        raise HTTPException(status_code=400, detail="任务数量已达上限")
    task = Task(
        conversation_id=body.conversation_id,
        owner_id=owner_id,
        text=body.text.strip(),
        team=body.team.strip() or "待分配",
        owner=body.owner.strip() or "待分配",
        due=body.due.strip() or "待定",
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)
    return {"code": 0, "message": "ok", "data": _task_to_dict(task)}


@router.post("/extract")
async def extract_tasks(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    await _load_conversation_messages(db, conversation_id, owner_id)
    text = await _load_messages(db, conversation_id)
    if not text.strip():
        return {"code": 0, "message": "ok", "data": {"source": "none", "tasks": [], "auto_completed": []}}

    # 1) 正则快速提取（毫秒级），先落库
    regex_items = _fallback_extract(text)
    await _persist_new_tasks(db, conversation_id, owner_id, regex_items)

    # 2) 正则命中不足时再调 LLM，避免每次多等一轮模型
    source = "regex" if regex_items else "none"
    if len(regex_items) < LLM_EXTRACT_MIN_REGEX_HITS:
        try:
            llm_items = await asyncio.wait_for(_llm_extract(text), timeout=EXTRACT_TIMEOUT_SECONDS)
            added = await _persist_new_tasks(db, conversation_id, owner_id, llm_items)
            if llm_items:
                source = "llm" if not regex_items else "regex+llm"
            elif not regex_items and added == 0:
                source = "none"
        except Exception as exc:
            logger.warning("LLM 任务提取失败，保留正则结果: %s", public_message(exc, category="llm"))
            if not regex_items:
                source = "none"

    auto_done = await _auto_complete_tasks(db, conversation_id, owner_id)
    all_tasks = await _list_conversation_tasks(db, conversation_id, owner_id)
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "source": source,
            "tasks": all_tasks,
            "auto_completed": [_task_to_dict(t) for t in auto_done],
        },
    }


@router.post("/auto-complete")
async def auto_complete_tasks(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    """根据会话进展自动勾选已完成的任务，并返回最新任务列表。"""
    await _load_conversation_messages(db, conversation_id, owner_id)
    await _auto_complete_tasks(db, conversation_id, owner_id)
    result = await db.execute(
        select(Task)
        .where(Task.conversation_id == conversation_id, Task.owner_id == owner_id)
        .order_by(Task.created_at)
    )
    return {
        "code": 0,
        "message": "ok",
        "data": [_task_to_dict(t) for t in result.scalars().all()],
    }


@router.patch("/{task_id}")
async def update_task(
    task_id: str,
    body: TaskUpdate,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    result = await db.execute(
        select(Task).where(Task.id == task_id, Task.owner_id == owner_id)
    )
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if body.done is not None:
        task.done = body.done
    if body.text is not None:
        task.text = body.text.strip() or task.text
    if body.team is not None:
        task.team = body.team.strip() or "待分配"
    if body.owner is not None:
        task.owner = body.owner.strip() or "待分配"
    if body.due is not None:
        task.due = body.due.strip() or "待定"
    await db.commit()
    await db.refresh(task)
    return {"code": 0, "message": "ok", "data": _task_to_dict(task)}


@router.delete("/{task_id}")
async def delete_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    result = await db.execute(delete(Task).where(Task.id == task_id, Task.owner_id == owner_id))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="任务不存在")
    await db.commit()
    return {"code": 0, "message": "ok", "data": {"id": task_id}}