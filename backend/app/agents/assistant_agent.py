"""AI 办公助手 Agent Orchestrator。

职责：
① 接收用户请求
② 维护 Conversation Memory（多轮对话记忆）
③ Intent Recognition（意图识别）
④ Tool Router（工具路由）
⑤ Tool Calling（调用 Tool）
⑥ 汇总 Tool 返回结果
⑦ SSE 流式输出（由 API 层转发）

Assistant 本身不负责具体业务实现，所有专业能力由 Tool 提供。
"""

from collections.abc import AsyncIterator
import asyncio
import hashlib
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import ToolContext, get_registry
from app.agents.intent import (
    IntentRecognizer,
    IntentResult,
    IntentType,
    WEB_SEARCH_COMPATIBLE_INTENTS,
    intent_from_force_tool,
)
from app.agents.tool_calling import ToolCallingExecutor
from app.agents.tools import ChatTool, register_default_tools
from app.core.config import settings
from app.core.owner_ticket import issue_owner_ticket
from app.models.assistant import Conversation, Message
from app.services import llm_service
from app.utils.reply_style import normalize_style
from app.services.calendar_client import fetch_meetings, format_meetings

logger = logging.getLogger(__name__)
register_default_tools()


def resolve_attendance_question(user_message: str, llm_question: Any = None) -> str:
    """考勤问句以用户原话为准，避免 LLM 改写丢掉团队等关键词。"""
    user_q = (user_message or "").strip()
    if user_q:
        return user_q
    return str(llm_question or "").strip()

# 单次请求送入 LLM 的历史消息上限（约最近 10 轮）
MAX_HISTORY_MESSAGES = 20
# 历史消息总字符预算，超出则丢弃更早的消息（优先保留最新上下文）
MAX_HISTORY_CHARS = 6000
# 历史总字符超过该值触发滚动摘要压缩（真正意义的长期记忆）
COMPRESS_THRESHOLD = 12000

# ── 长期记忆摘要（首字 SLA 优化）─────────────────────────────
# 摘要由后台任务异步生成并缓存：本轮直接窗口截断，绝不在用户可见的
# 第一个字之前再插入一次完整的模型调用；缓存命中后后续轮次自动带上摘要。
_SUMMARY_CACHE: dict[str, str] = {}
_SUMMARY_PENDING: set[str] = set()
_BACKGROUND_TASKS: set[asyncio.Task] = set()
_SUMMARY_SYSTEM = (
    "你是对话记忆压缩器。请将以下历史对话压缩为不超过300字的中文摘要，"
    "保留关键事实、用户偏好、未完成事项、已确认结论。只输出摘要正文。"
)

# 已附带图片时，口语改图/配文若误判为 chat，强制走图生图
_IMAGE_ATTACH_EDIT = re.compile(
    r"(改成|改为|变成|换成|修改为|改图|图生图|文生图|生图|配图|画一|画个|"
    r"生成.{0,6}图|加上.{0,10}(字|文|话|语)|附带.{0,10}(字|文|话|语|论))",
    re.I,
)


def _file_note_has_image(file_note: str) -> bool:
    note = (file_note or "").lower()
    if "image/" in note:
        return True
    return bool(re.search(r"\.(png|jpe?g|webp|gif)\b", note, re.I))


class ConversationMemory:
    """多轮对话记忆：加载历史 → 滚动摘要压缩 → 窗口截断 → 送入 LLM。"""

    def __init__(
        self,
        db: AsyncSession,
        conversation_id: str,
        max_messages: int = MAX_HISTORY_MESSAGES,
        max_chars: int = MAX_HISTORY_CHARS,
        compress_threshold: int = COMPRESS_THRESHOLD,
    ) -> None:
        self.db = db
        self.conversation_id = conversation_id
        self.max_messages = max_messages
        self.max_chars = max_chars
        self.compress_threshold = compress_threshold
        self._current_user_msg: Message | None = None

    async def load_rows(self) -> list[Message]:
        result = await self.db.execute(
            select(Message)
            .where(Message.conversation_id == self.conversation_id)
            .order_by(Message.created_at)
        )
        return list(result.scalars().all())

    async def add_user(self, content: str, file_ids: list[str] = None) -> Message:
        msg = Message(
            conversation_id=self.conversation_id,
            role="user",
            content=content,
            file_ids=",".join(file_ids or []),
        )
        self.db.add(msg)
        await self.db.flush()
        self._current_user_msg = msg
        # 首条消息作为会话标题
        result = await self.db.execute(
            select(Conversation).where(Conversation.id == self.conversation_id)
        )
        conv = result.scalar_one_or_none()
        if conv and conv.title == "新对话":
            conv.title = content.strip()[:40] or "新对话"
        await self.db.commit()
        return msg

    async def add_assistant(
        self,
        content: str,
        artifacts: list[dict] | None = None,
        *,
        stopped: bool = False,
    ) -> Message:
        import json

        artifacts_json = ""
        if artifacts:
            try:
                artifacts_json = json.dumps(artifacts, ensure_ascii=False)
            except (TypeError, ValueError) as exc:
                logger.warning("artifacts 序列化失败，跳过落库: %s", exc)
                artifacts_json = ""
        msg = Message(
            conversation_id=self.conversation_id,
            role="assistant",
            content=content,
            artifacts=artifacts_json,
            stopped=bool(stopped),
        )
        self.db.add(msg)
        await self.db.commit()
        await self.db.refresh(msg)
        return msg

    async def _compress(self, history: list[dict[str, str]]) -> list[dict[str, str]]:
        """滚动摘要：历史过长时压缩最旧的 60%，保留最近内容。

        首字 SLA：LLM 摘要移出关键路径（后台异步 + 缓存），本轮零等待直接截断。
        """
        total = sum(len(item["content"]) for item in history)
        if total <= self.compress_threshold:
            return history

        cut = max(1, int(len(history) * 0.6))
        old_part = history[:cut]
        recent_part = history[cut:]
        fingerprint = hashlib.sha1(
            "\n".join(f"{m['role']}:{m['content']}" for m in old_part).encode(
                "utf-8", "ignore"
            )
        ).hexdigest()
        key = f"{self.conversation_id}:{fingerprint}"

        cached = _SUMMARY_CACHE.get(key)
        if cached:
            return [
                {"role": "system", "content": f"【历史对话摘要】{cached}"},
                *recent_part,
            ]

        if key not in _SUMMARY_PENDING:
            _SUMMARY_PENDING.add(key)
            task = asyncio.create_task(self._build_summary(key, old_part))
            _BACKGROUND_TASKS.add(task)
            task.add_done_callback(_BACKGROUND_TASKS.discard)
        # 本轮不等待模型：直接保留最近窗口，保证首字不被压缩阻塞
        return history[-self.max_messages :]

    async def _build_summary(
        self, key: str, old_part: list[dict[str, str]]
    ) -> None:
        """后台生成摘要并缓存，异常一律吞掉，不影响任何前台请求。"""
        try:
            parts: list[str] = []

            async def _collect() -> None:
                async for piece in llm_service.chat_stream(
                    old_part, system=_SUMMARY_SYSTEM
                ):
                    parts.append(piece)

            await asyncio.wait_for(
                _collect(),
                timeout=float(settings.assistant_compress_timeout_seconds),
            )
            text = "".join(parts).strip()
            if text:
                _SUMMARY_CACHE[key] = text[:600]
                logger.info("[memory] 后台历史摘要已缓存 key=%s", key[:16])
        except Exception as exc:  # noqa: BLE001
            logger.debug("[memory] 后台历史摘要生成失败: %s", type(exc).__name__)
        finally:
            _SUMMARY_PENDING.discard(key)

    def _trim(self, history: list[dict[str, str]]) -> list[dict[str, str]]:
        history = history[-self.max_messages :]
        budget = self.max_chars
        trimmed: list[dict[str, str]] = []
        for item in reversed(history):
            if budget <= 0 and trimmed:
                break
            budget -= len(item["content"])
            trimmed.append(item)
        return list(reversed(trimmed))

    async def prepare(
        self, latest_user_content: str | None = None
    ) -> list[dict[str, str]]:
        """组装送入 LLM/Tool 的历史上下文。

        规则：
        - 用户消息始终保留（含被中断轮次的提问）
        - 标记 stopped 的助手消息仅用于页面展示，不进入 LLM 上下文
        """
        rows = await self.load_rows()
        history: list[dict[str, str]] = []
        for m in rows:
            # 截断/停止的 AI 回复：落库可回溯，但不送入大模型（省 token、防污染）
            if m.role == "assistant" and bool(getattr(m, "stopped", False)):
                continue
            if self._current_user_msg and m.id == self._current_user_msg.id:
                content = latest_user_content or m.content
            else:
                content = m.content
            history.append({"role": m.role, "content": content})
        history = await self._compress(history)
        history = self._trim(history)
        return history


class AssistantAgent:
    """AI 办公助手 Orchestrator：意图识别 + Tool Router + Tool Calling + 结果汇总。"""

    def __init__(self, db: AsyncSession, conversation_id: str, role: str | None = None) -> None:
        self.db = db
        self.conversation_id = conversation_id
        self.role = (role or "").strip()
        self.memory = ConversationMemory(db, conversation_id)
        self.executor = ToolCallingExecutor()
        self.last_tool_name: str | None = None
        self.last_result: Any = None
        self.last_intent: IntentResult | None = None

    async def run_stream(self, request: dict[str, Any]) -> AsyncIterator[str]:
        """Orchestrator 主流程：记忆 → 意图 → 日历注入 → 路由 → Tool Calling → 汇总流式输出。"""
        message = (request.get("message") or "").strip()
        file_ids = request.get("file_ids") or []
        file_note = request.get("file_note") or ""
        owner_id = request.get("owner_id") or ""

        await self.memory.add_user(message, file_ids)

        # ③ Intent Recognition：带入近期历史（跳过 stopped），支持「做成 PPT」等多轮跟进
        load_rows = getattr(self.memory, "load_rows", None)
        prior_rows = await load_rows() if callable(load_rows) else []
        prior_history: list[dict[str, str]] = []
        for m in prior_rows:
            if m.role == "assistant" and bool(getattr(m, "stopped", False)):
                continue
            # 当前刚写入的用户消息仍放入，供 LLM 对照；规则路径不依赖历史
            prior_history.append({"role": m.role, "content": m.content or ""})
        prior_history = prior_history[-8:]
        force_tool = (request.get("force_tool") or "").strip()
        web_search = bool(request.get("web_search"))

        # ③ Intent Recognition 与历史准备并行：两者互不依赖，串行会白白叠加
        # 一次 DB 往返 + 意图等待；并行后首字路径只取两者中较慢的一个。
        base_content = message
        if file_note:
            base_content = f"{base_content}\n\n{file_note}"

        async def _resolve_intent() -> IntentResult:
            if force_tool:
                forced = intent_from_force_tool(force_tool, message)
                if forced is not None:
                    logger.info(
                        "[orchestrator] force_tool=%s query=%s", force_tool, message[:80]
                    )
                    return forced
                logger.warning(
                    "[orchestrator] invalid force_tool=%s, fallback to intent", force_tool
                )
                return await IntentRecognizer(history=prior_history).recognize(message)
            r = await IntentRecognizer(history=prior_history).recognize(message)
            if web_search:
                if r.intent in WEB_SEARCH_COMPATIBLE_INTENTS:
                    prior = r.tool_name
                    r = IntentResult(
                        intent=IntentType.BROWSER,
                        params={"query": message},
                        source="web_search",
                    )
                    logger.info(
                        "[orchestrator] web_search enabled, route browser_tool (was %s)",
                        prior,
                    )
                else:
                    logger.info(
                        "[orchestrator] web_search enabled but keep specialized tool=%s",
                        r.tool_name,
                    )
            return r

        # 投机快速通道：只有「规则未命中」才需要 LLM 意图识别（最慢的一段）。
        # 让 chat 回答流与意图识别同时启动：绝大多数情况下意图就是 chat_tool，
        # 首字不必再等意图识别；若识别出其它工具，则丢弃预取流回退完整路由，
        # 功能完全不受损。
        rule_hit = IntentRecognizer(history=prior_history)._match_rule(message)
        speculate = (
            not force_tool
            and not web_search
            and not file_ids
            and not file_note
            and rule_hit is None
        )

        prefetch_gen = None
        prefetch_task = None
        prefetch_first: list[str] = []
        fast_style = normalize_style(request.get("reply_style"))

        if speculate:
            fast_history = await self.memory.prepare(base_content)
            fast_history = [
                {
                    "role": "system",
                    "content": f"【本轮回复风格：{fast_style}】请严格按该风格作答，不要沿用历史回复的篇幅与语气。",
                },
                *fast_history,
            ]
            # 直接复用 ChatTool 构造请求，保证与正式路径的 prompt 完全一致
            prefetch_gen = ChatTool().run(
                {"history": fast_history, "reply_style": fast_style}
            )

            async def _prefetch() -> None:
                try:
                    async for piece in prefetch_gen:
                        prefetch_first.append(piece)
                        return  # 只预取第一块，生成器挂起待后续继续消费
                except Exception as exc:  # noqa: BLE001
                    logger.debug("[speculate] 预取首块失败: %s", type(exc).__name__)

            prefetch_task = asyncio.create_task(_prefetch())

        intent_task = asyncio.create_task(_resolve_intent())
        history_task = asyncio.create_task(self.memory.prepare(base_content))
        result, history = await asyncio.gather(intent_task, history_task)

        if speculate:
            # 等预取首块落地；此时意图识别已完成，两者取最大值而非相加
            if prefetch_task is not None:
                await prefetch_task
            if (
                result.intent == IntentType.CHAT
                and not result.params.get("fetch_calendar")
                and prefetch_first
            ):
                self.last_tool_name = "chat_tool"
                logger.info("[orchestrator] 投机命中 chat_tool，首字提前输出")
                yield prefetch_first[0]
                async for piece in prefetch_gen:
                    yield piece
                return
            # 未命中：丢弃预取流，走完整路由流程
            if prefetch_gen is not None:
                try:
                    await prefetch_gen.aclose()
                except BaseException:  # noqa: BLE001
                    pass

        # ③.4 上传了参考图且话术像改图/配文：避免 LLM/规则漏判成 chat 后幻觉文件名
        if (
            not force_tool
            and file_ids
            and result.intent in (IntentType.CHAT, IntentType.DOCUMENT)
            and _file_note_has_image(file_note)
            and _IMAGE_ATTACH_EDIT.search(message)
        ):
            logger.info(
                "[orchestrator] image_attach override %s -> image_gen_tool query=%s",
                result.tool_name,
                message[:80],
            )
            result = IntentResult(
                intent=IntentType.IMAGE_GEN,
                params={"prompt": message},
                source="image_attach",
            )

        # ③.5 日历数据注入：检测到"总结今天的会议"等意图时，自动拉取日历接口
        calendar_context = ""
        calendar_error = ""
        if result.params.get("fetch_calendar") and owner_id:
            try:
                ticket, _ = issue_owner_ticket(owner_id, getattr(self, "role", None) or "employee")
                meetings = await fetch_meetings(owner_id, ticket)
                calendar_context = format_meetings(meetings)
                logger.info("[orchestrator] 日历拉取: %d 场会议", len(meetings))
            except Exception as exc:
                calendar_error = "日历服务暂时不可用，无法获取今日会议。"
                logger.warning("[orchestrator] 日历拉取失败: %s", exc)

        # 日历上下文在历史准备完成后追加到最后一条用户消息（与串行版本等价）
        if calendar_context or calendar_error:
            extra = (
                f"以下是今日会议记录：\n{calendar_context}"
                if calendar_context
                else calendar_error
            )
            for item in reversed(history):
                if item.get("role") == "user":
                    item["content"] = f"{item['content']}\n\n{extra}"
                    break
        # P1：仅允许白名单风格，防止客户端任意字符串注入 system 历史
        reply_style = normalize_style(request.get("reply_style"))
        history = [
            {
                "role": "system",
                "content": f"【本轮回复风格：{reply_style}】请严格按该风格作答，不要沿用历史回复的篇幅与语气。",
            },
            *history,
        ]

        # ④ Tool Router：意图与 Tool 一一对应
        tool = get_registry().get(result.tool_name) or ChatTool()
        self.last_tool_name = tool.name
        params: dict[str, Any] = dict(result.params)
        params.setdefault("history", history)
        params["reply_style"] = reply_style
        logger.info("[orchestrator] reply_style=%s tool=%s", params["reply_style"], tool.name)
        # 文件类 Tool：文件 id 以请求携带为准（LLM 无法感知文件 id，可能返回空/幻觉值）
        if tool.name in ("document_tool", "excel_tool", "summary_tool", "translate_tool"):
            params["file_ids"] = file_ids
            logger.info("[%s] request file_ids=%s -> params file_ids=%s", tool.name, file_ids, params["file_ids"])
        if tool.name == "image_gen_tool":
            params["file_ids"] = file_ids
            if not (params.get("prompt") or "").strip():
                params["prompt"] = message
            logger.info(
                "[image_gen_tool] file_ids=%s prompt_len=%d",
                file_ids,
                len(params.get("prompt") or ""),
            )
        if tool.name == "attendance_tool":
            # 始终以用户原话为 question，避免 LLM 改写/丢掉「团队」等关键词
            params["question"] = resolve_attendance_question(message, params.get("question"))
            # 问句含团队/全员时，丢掉易误导的 action=today
            q = str(params.get("question") or "")
            if any(k in q for k in ("团队", "部门", "全员", "下属", "所有人")):
                act = str(params.get("action") or "").strip().lower()
                if act in {"today", "today_status", "summary", "self"}:
                    params.pop("action", None)
            logger.info(
                "[attendance_tool] action=%s question=%s role=%s",
                params.get("action"),
                (params.get("question") or "")[:80],
                self.role,
            )
        # PPT：有附件时把文件理解摘要注入 reference_text，便于按文件内容生成大纲
        if tool.name == "ppt_tool":
            params["file_ids"] = file_ids
            existing_ref = (params.get("reference_text") or "").strip()
            if file_note and not existing_ref:
                params["reference_text"] = file_note[:8000]
            elif existing_ref:
                params["reference_text"] = existing_ref[:8000]
            # 多轮跟进「做成 PPT」：从历史助手消息中抽取分析正文作参考
            if not (params.get("reference_text") or "").strip():
                for item in reversed(prior_history):
                    if item.get("role") == "assistant" and (item.get("content") or "").strip():
                        params["reference_text"] = item["content"][:8000]
                        break
            logger.info(
                "[ppt_tool] file_ids=%s reference_len=%d",
                file_ids,
                len(params.get("reference_text") or ""),
            )
        # ⑤⑥ Tool Calling + 结果汇总（统一执行器：上下文注入/计时/记录/日志）
        context = ToolContext(
            conversation_id=self.conversation_id,
            owner_id=owner_id,
            history=history,
            db=self.db,
            role=self.role or (request.get("role") or ""),
        )
        async for piece in self.executor.execute_stream(tool, params, context):
            yield piece
        # ⑥ 汇总 Tool 返回结果（结构化 data/artifacts 供上层/Agent 协议使用）
        record = self.executor.last_record
        self.last_result = record.result if record else None

        # ⑥.5 智能数据汇报：Excel 分析完成后自动串联 PPT（next_action=ppt）
        if (
            tool.name == "excel_tool"
            and self.last_result is not None
            and getattr(self.last_result, "next_action", None) == "ppt"
        ):
            insight = ""
            data = getattr(self.last_result, "data", None) or {}
            if isinstance(data, dict):
                insight = str(data.get("insight") or self.last_result.full_text or "")[:8000]
                fname = str(data.get("filename") or "数据分析")
            else:
                insight = (getattr(self.last_result, "full_text", None) or "")[:8000]
                fname = "数据分析"
            if insight.strip():
                bridge = (
                    "\n\n——\n"
                    "已完成 Excel 分析，正在自动生成数据分析 PPT（智能数据汇报）…\n\n"
                )
                for i in range(0, len(bridge), 40):
                    yield bridge[i : i + 40]
                ppt_tool = get_registry().get("ppt_tool")
                if ppt_tool is not None:
                    stem = fname.rsplit(".", 1)[0] if fname else "数据分析"
                    ppt_params: dict[str, Any] = {
                        "title": f"{stem} 数据分析汇报",
                        "pages": 8,
                        "style": "科技蓝",
                        "reference_text": insight,
                        "reply_style": reply_style,
                        "history": history,
                        "file_ids": file_ids,
                    }
                    self.last_tool_name = ppt_tool.name
                    async for piece in self.executor.execute_stream(ppt_tool, ppt_params, context):
                        yield piece
                    record = self.executor.last_record
                    self.last_result = record.result if record else self.last_result
        return

    async def run_once(self, request: dict[str, Any]) -> str:
        chunks: list[str] = []
        async for piece in self.run_stream(request):
            chunks.append(piece)
        return "".join(chunks)

    def _last_artifacts(self) -> list[dict] | None:
        result = self.last_result
        if result is None:
            return None
        arts = getattr(result, "artifacts", None)
        return list(arts) if arts else None

    async def save_assistant(self, content: str, *, stopped: bool = False) -> str:
        artifacts = None if stopped else self._last_artifacts()
        msg = await self.memory.add_assistant(
            content, artifacts=artifacts, stopped=stopped
        )
        return msg.id

    async def save_assistant_independent(
        self, content: str, *, stopped: bool = False
    ) -> str:
        """用独立 DB session 保存回复。

        流式中断/取消场景下，主 session 的事务可能已被取消关闭，
        无法复用，必须新建 session 才能落库。
        stopped=True：截断回复仅用于聊天回溯，不进入后续 LLM 上下文。
        """
        import json

        from app.db.session import SessionLocal

        # 中断场景通常工具未完成，不挂载可能不完整的 artifacts
        artifacts = None if stopped else self._last_artifacts()
        artifacts_json = ""
        if artifacts:
            try:
                artifacts_json = json.dumps(artifacts, ensure_ascii=False)
            except (TypeError, ValueError) as exc:
                logger.warning("artifacts 独立会话序列化失败: %s", exc)

        async with SessionLocal() as session:
            msg = Message(
                conversation_id=self.conversation_id,
                role="assistant",
                content=content or "",
                artifacts=artifacts_json,
                stopped=bool(stopped),
            )
            session.add(msg)
            await session.commit()
            return msg.id

    async def has_final_assistant_after_latest_user(self) -> bool:
        """完整回复是否已落库（取消与完成竞态时避免再写 stopped 副本）。

        从最新消息向前看：若先遇到 stopped=False 的助手消息（尚未碰到用户消息），
        说明正常完成路径已提交。
        """
        from app.db.session import SessionLocal

        async with SessionLocal() as session:
            result = await session.execute(
                select(Message)
                .where(Message.conversation_id == self.conversation_id)
                .order_by(Message.created_at.desc())
                .limit(8)
            )
            rows = list(result.scalars().all())
            for m in rows:
                if m.role == "user":
                    return False
                if m.role == "assistant" and not bool(getattr(m, "stopped", False)):
                    return True
            return False

    async def has_assistant_after_latest_user(self) -> bool:
        """最新用户消息之后是否已有任意助手回复（含 stopped）。

        取消落库可能被 producer CancelledError 与 consumer finally 各触发一次；
        若只认「完整回复」会漏判，导致两条「已停止生成」入库。
        """
        from app.db.session import SessionLocal

        async with SessionLocal() as session:
            result = await session.execute(
                select(Message)
                .where(Message.conversation_id == self.conversation_id)
                .order_by(Message.created_at.desc())
                .limit(8)
            )
            rows = list(result.scalars().all())
            for m in rows:
                if m.role == "user":
                    return False
                if m.role == "assistant":
                    return True
            return False
