"""AI 办公助手的专业能力 Tool 集。

每个 Tool 对应一项专业能力，通过统一协议（params -> 流式文本）被 Orchestrator 调用。
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime, timedelta

from app.agents.base import BaseTool, ToolContext
from app.services import llm_service
from app.services.document_understanding import (
    format_summary,
    load_attached_files_text,
    understand_file,
)
from app.services.ppt_service import generate_outline
from app.utils.paths import sanitize_filename
from app.utils.reply_style import build_chat_system, with_reply_style, with_style_suffix

logger = logging.getLogger("agents.tools")

CHAT_SYSTEM = build_chat_system("正式")

# 日期注入：让 LLM 知道今天是几号，避免周报写死"2024年6月17日"之类
_WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _date_injection() -> str:
    now = datetime.now()
    weekday = _WEEKDAYS[now.weekday()]
    today = now.strftime("%Y年%m月%d日")
    monday = (now - timedelta(days=now.weekday())).strftime("%Y年%m月%d日")
    return (
        f"\n\n【系统信息：今天是{today}（{weekday}），本周一是{monday}。"
        f"涉及周报、汇报周期时，汇报周期必须写「{monday}至{today}」（本周一至今天），"
        f"涉及日期一律以本系统信息为准，禁止编造固定日期。】"
    )

# 简洁模式超限后的二次精简（一次额外 LLM 调用，保证字数硬达标）
CONDENSE_SYSTEM = "你是文本压缩助手：把用户给出的回答压缩到 150 字以内，只保留 3～5 条要点，禁止 Markdown 标题，直接输出精简结果。"


async def _condense(text: str) -> str:
    try:
        condensed = await llm_service.chat_once(
            f"请把下面的回答压缩到 150 字以内、只保留 3～5 条要点，直接输出精简后的内容：\n{text}",
            system=CONDENSE_SYSTEM,
        )
        condensed = condensed.strip()
        if condensed:
            return condensed[:200]
    except Exception:
        pass
    return text[:150].rstrip() + "…"

SUMMARY_SYSTEM = (
    "你是专业的会议纪要总结助手。请根据用户提供的内容（会议记录、讨论文本等），"
    "输出结构化总结，包含：会议主题、核心结论、要点明细、待办事项（带负责人与时间，如未提供则用「待确认」）。"
    "使用简洁的中文 Markdown 格式，不要编造原文没有的信息。"
)

TRANSLATE_SYSTEM = (
    "你是专业翻译助手。将用户提供的内容翻译为目标语言，保持原意与专业术语准确，"
    "输出时只给出译文本身，不要附加解释或前后缀说明。"
)


class ChatTool(BaseTool):
    """默认对话能力：多轮上下文自由问答（兜底 Tool）。"""

    name = "chat_tool"
    description = "通用对话、问答、写作、分析等未被其他 Tool 覆盖的能力"
    params_schema = {
        "type": "object",
        "properties": {"history": {"type": "array", "description": "多轮对话历史"}},
    }

    async def run(self, params: dict) -> AsyncIterator[str]:
        history: list[dict[str, str]] = params.get("history") or []
        style = params.get("reply_style")
        system = build_chat_system(style) + _date_injection()
        # 推理层硬约束：风格指令追加到最后一条用户消息末尾（比仅注入 System 强）
        if history:
            last = dict(history[-1])
            last["content"] = with_style_suffix(last["content"], style)
            history = [*history[:-1], last]
        if style != "简洁":
            async for piece in llm_service.chat_stream(history, system=system):
                yield piece
            return
        # 简洁模式：边生成边输出，累计到 150 字即停止。
        # 首字 SLA：不再「收集完整输出 → 二次压缩」后才出字，
        # 既省掉一次额外 LLM 调用，也让第一个字随模型首 token 立即到达。
        produced = 0
        async for piece in llm_service.chat_stream(history, system=system):
            if produced >= 150:
                break
            out = piece[: 150 - produced]
            if out:
                produced += len(out)
                yield out


class SummaryTool(BaseTool):
    """会议纪要 / 长文本总结。"""

    name = "summary_tool"
    description = "总结会议纪要、提炼要点与待办事项"
    params_schema = {
        "type": "object",
        "properties": {"text": {"type": "string", "description": "待总结的内容"}},
        "required": ["text"],
    }

    async def run(self, params: dict) -> AsyncIterator[str]:
        history: list[dict[str, str]] = params.get("history") or []
        # 优先使用最新用户消息（含文件上下文 file_note），LLM 才能总结到附件内容
        if history and history[-1].get("role") == "user" and history[-1].get("content"):
            text = history[-1]["content"]
        else:
            text = (params.get("text") or "").strip() or "（用户未提供具体内容）"

        file_ids: list[str] = params.get("file_ids") or []
        ctx: ToolContext | None = params.get("_ctx")
        db = getattr(ctx, "db", None) if ctx else None
        owner_id = getattr(ctx, "owner_id", "") if ctx else ""
        if file_ids and db is not None:
            file_body = await load_attached_files_text(file_ids, db, owner_id)
            if file_body:
                text = f"{text}\n\n--- 以下为上传附件正文 ---\n{file_body}"

        style = params.get("reply_style")
        history_payload = [
            {"role": "user", "content": with_style_suffix(f"请总结以下内容：\n{text}", style)}
        ]
        system = with_reply_style(SUMMARY_SYSTEM, style)
        if style != "简洁":
            async for piece in llm_service.chat_stream(history_payload, system=system):
                yield piece
            return
        chunks: list[str] = []
        async for piece in llm_service.chat_stream(history_payload, system=system):
            chunks.append(piece)
        text = "".join(chunks)
        if len(text) > 150:
            text = await _condense(text)
        for i in range(0, len(text), 40):
            yield text[i : i + 40]


class TranslateTool(BaseTool):
    """多语种翻译与润色。"""

    name = "translate_tool"
    description = "翻译内容、多语种互译与润色"
    params_schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "待翻译的内容"},
            "target_lang": {"type": "string", "description": "目标语言，默认中文"},
        },
        "required": ["text"],
    }

    async def run(self, params: dict) -> AsyncIterator[str]:
        history: list[dict[str, str]] = params.get("history") or []
        if history and history[-1].get("role") == "user" and history[-1].get("content"):
            text = history[-1]["content"]
        else:
            text = (params.get("text") or "").strip() or "（用户未提供具体内容）"

        target = (params.get("target_lang") or "").strip()
        if not target:
            from app.agents.intent import _infer_target_lang

            target = _infer_target_lang(text)

        file_ids: list[str] = params.get("file_ids") or []
        ctx: ToolContext | None = params.get("_ctx")
        db = getattr(ctx, "db", None) if ctx else None
        owner_id = getattr(ctx, "owner_id", "") if ctx else ""
        if file_ids and db is not None:
            file_body = await load_attached_files_text(file_ids, db, owner_id)
            if file_body:
                text = f"{text}\n\n--- 以下为上传附件正文 ---\n{file_body}"

        # 翻译任务输出完整译文，不受「简洁/正式/详细」篇幅约束影响
        history_payload = [
            {
                "role": "user",
                "content": f"请将以下内容翻译成{target}，保持专业术语准确，只输出译文本身：\n{text}",
            }
        ]
        async for piece in llm_service.chat_stream(history_payload, system=TRANSLATE_SYSTEM):
            yield piece


class PptTool(BaseTool):
    """PPT Agent：大纲生成 → pptx 构建 → MinIO 上传 → 返回下载产物。"""

    name = "ppt_tool"
    description = "根据主题生成 PPT 大纲、自动配图并产出 .pptx 演示文稿文件"
    params_schema = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "PPT 主题"},
            "pages": {"type": "integer", "description": "页数，默认 8"},
            "style": {"type": "string", "description": "文案风格，默认科技蓝"},
            "reference_text": {"type": "string", "description": "参考资料文本"},
            "outline": {"type": "object", "description": "已有大纲（直接生成，跳过 LLM）"},
        },
        "required": ["title"],
    }

    async def run(self, params: dict) -> AsyncIterator[str]:
        from app.agents.base import ToolResult
        from app.services.ppt_service import build_ppt_from_outline, resolve_style, upload_ppt_artifact

        self.result = None

        title = (params.get("title") or "").strip() or "AI Agent 智能自动化办公系统"
        try:
            pages = int(params.get("pages") or 8)
        except (TypeError, ValueError):
            pages = 8
        pages = max(1, min(pages, 30))
        # 与 PPT Agent 默认统一为「科技蓝」，避免助手产物变白底旧版式
        style = resolve_style(params.get("style"))
        reference_text = (params.get("reference_text") or "").strip() or None
        outline = params.get("outline")

        # 1. 大纲：已有则复用，否则 LLM 生成
        if not isinstance(outline, dict):
            outline = await generate_outline(title, pages, style, reference_text)

        # 1.5 自动配图（与 PPT Agent /generate with_images 对齐；失败则继续无图构建）
        from app.services.ppt_service import illustrate_outline

        try:
            illustrated = await illustrate_outline(
                outline, style=style, deck_title=outline.get("title") or title
            )
            if isinstance(illustrated, dict) and illustrated.get("slides"):
                outline = {**outline, "slides": illustrated["slides"]}
                n = int(illustrated.get("illustrated_count") or 0)
                if n > 0:
                    logger.info("[ppt_tool] illustrated_count=%s", n)
        except Exception as exc:
            logger.warning("[ppt_tool] 自动配图失败，继续无图构建: %s", exc)

        # 2. 构建 .pptx
        built = build_ppt_from_outline(outline, style)
        if isinstance(built, tuple):
            path, _notes_warnings = built
        else:
            # 兼容旧版/第三方构建器只返回路径；None 会在真实上传时给出明确错误，
            # 测试替身仍可验证前置编排逻辑。
            path, _notes_warnings = built, []

        # 3. 上传 MinIO（失败时降级为本地下载接口）
        try:
            artifact: dict = upload_ppt_artifact(path)
        except Exception:
            if path is None:
                raise RuntimeError("PPT 构建器未返回文件")
            artifact = {
                "name": path.name,
                "size": path.stat().st_size,
                "url": f"/api/v1/ppt/download/{path.name}",
                "object_key": "",
            }

        context: ToolContext | None = params.get("_ctx")
        if path is not None and context and getattr(context, "db", None) and getattr(context, "owner_id", ""):
            from app.services.artifact_registry import register_artifact

            await register_artifact(context.db, path.name, context.owner_id)

        slides = outline.get("slides") or []
        artifact_name = artifact.get("name") or (path.name if path is not None else "generated.pptx")
        artifact_size = int(artifact.get("size") or (path.stat().st_size if path is not None else 0))
        # 先写入结构化结果，再流式输出（避免执行器在末尾读不到 result）
        self.result = ToolResult(
            data={"title": outline.get("title"), "pages": len(slides)},
            artifacts=[
                {
                    "name": artifact_name,
                    "size": artifact_size,
                    "url": artifact["url"],
                    "object_key": artifact.get("object_key") or "",
                }
            ],
            next_action="download",
        )

        # 流式输出：大纲摘要 + 引导使用下方下载卡片（勿输出裸相对路径，避免浏览器当搜索词）
        lines = [
            f"PPT 主题：{outline.get('title', title)}",
            f"副标题：{outline.get('subtitle') or 'AI Agent 智能自动化办公系统'}",
            f"风格：{style} · 共 {len(slides)} 页",
            "",
        ]
        for slide in slides:
            lines.append(f"第 {slide.get('page', '')} 页：{slide.get('title', '')}")
            bullets = slide.get("bullets") or []
            if isinstance(bullets, list) and bullets:
                for b in bullets[:6]:
                    lines.append(f"  · {b}")
            else:
                content = slide.get("content") or ""
                if content:
                    lines.append(f"    {content[:120]}")
            lines.append("")
        lines.append(
            f"PPT 已按「PPT Agent · {style}」常规主题方案生成（含背景色与要点版式）。"
            f"请点击下方「下载 PPT」卡片获取文件（{artifact_name}）。"
        )
        text = "\n".join(lines).strip()
        for i in range(0, len(text), 40):
            yield text[i : i + 40]


class DocumentTool(BaseTool):
    """文件理解：解析上传文件并生成结构化摘要（通过 ToolContext 访问会话内文件）。"""

    name = "document_tool"
    description = "理解上传的文档/文件，提取关键信息与洞察"
    params_schema = {
        "type": "object",
        "properties": {"file_ids": {"type": "array", "items": {"type": "string"}}},
    }

    async def run(self, params: dict) -> AsyncIterator[str]:
        context: ToolContext | None = params.get("_ctx")
        file_ids: list[str] = params.get("file_ids") or []
        db = getattr(context, "db", None) if context else None

        if db is None or not file_ids:
            yield (
                "未找到需要理解的文件。请先在对话框上传 PDF / Word / 文本等可解析文件，"
                "再发送「分析文档」或针对该文件提问。"
                "暂不支持纯扫描图片（无文字层）；可将内容复制为文本后提问。"
            )
            return

        from sqlalchemy import select

        from app.models.assistant import UploadedFile

        owner_id = getattr(context, "owner_id", "") if context else ""
        query = select(UploadedFile).where(UploadedFile.id.in_(file_ids))
        if owner_id:
            query = query.where(UploadedFile.owner_id == owner_id)
        result = await db.execute(query)
        files = list(result.scalars().all())
        if not files:
            yield (
                "未找到需要理解的文件（可能无权访问或文件已删除）。"
                "请重新上传 PDF / Word / txt / md 等可解析格式后再试。"
            )
            return

        parts: list[str] = []
        for f in files:
            try:
                summary = await asyncio.wait_for(
                    understand_file(f.filename, f.object_key), timeout=120
                )
            except Exception as exc:
                summary = {
                    "summary": f"文件「{sanitize_filename(f.filename)}」理解失败：{exc}",
                    "key_points": [],
                    "topics": [],
                    "error": str(exc),
                }
            # 回写摘要，后续对话直接注入上下文，避免重复解析
            if summary.get("error") is None and not f.summary:
                f.summary = json.dumps(summary, ensure_ascii=False)
                await db.commit()
            if summary.get("error"):
                parts.append(
                    format_summary(f.filename, summary)
                    + "\n建议：确认文件含可复制文字，或改传 PDF/Word/文本后再试。"
                )
            else:
                text_body = (summary.get("summary") or "").strip()
                if not text_body or "暂无可解析" in text_body:
                    parts.append(
                        format_summary(f.filename, summary)
                        + "\n建议：该文件可能是扫描件或加密文档，请改传可解析文本/PDF，或直接粘贴正文。"
                    )
                else:
                    parts.append(format_summary(f.filename, summary))
        text = "\n\n".join(parts)
        for i in range(0, len(text), 40):
            yield text[i : i + 40]


class ImageGenTool(BaseTool):
    """文生图 / 图生图：Turbo 理解 → Seedream 出图 → MinIO + 下载产物。

    多张参考图时按方案 A：拆成「每张参考图一次独立图生图」，返回多张产物。
    """

    name = "image_gen_tool"
    description = "根据文字描述生成图片；上传参考图时可做图生图 / 风格改图；多张参考图会分别出图"
    # 多图串行：plan + 最多 MAX_SPLIT_I2I 张 ×（可选 refine + Seedream）
    timeout_seconds = 900
    params_schema = {
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "生图描述"},
            "message": {"type": "string", "description": "用户原文（与 prompt 二选一）"},
            "file_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "参考图文件 ID（可选，有则图生图）",
            },
            "size": {"type": "string", "description": "输出尺寸，如 2K / 4K"},
        },
    }

    async def run(self, params: dict) -> AsyncIterator[str]:
        from fastapi import HTTPException
        from sqlalchemy import select

        from app.agents.base import ToolResult
        from app.core.rate_limit import acquire_inflight, check_rate_limit, release_inflight
        from app.models.assistant import UploadedFile
        from app.services import minio_service
        from app.services.artifact_registry import register_artifact
        from app.services.image_gen_service import (
            MAX_SPLIT_I2I,
            ImageGenError,
            _MAX_REF_BYTES,
            _MAX_REF_IMAGES,
            _MAX_REF_TOTAL_BYTES,
            generate_image,
            image_gen_configured,
            looks_like_image,
            normalize_image_size,
            plan_per_image_prompts,
            refine_image_prompt,
            sanitize_image_prompt,
            save_generated_image,
        )

        self.result = None
        context: ToolContext | None = params.get("_ctx")
        # P2：file_ids 去重且保序
        seen_ids: set[str] = set()
        file_ids: list[str] = []
        for x in params.get("file_ids") or []:
            fid = str(x).strip()
            if not fid or fid in seen_ids:
                continue
            seen_ids.add(fid)
            file_ids.append(fid)
        user_text = (
            (params.get("prompt") or "").strip()
            or (params.get("message") or "").strip()
            or (params.get("title") or "").strip()
        )
        size = normalize_image_size((params.get("size") or "").strip() or None)

        if not image_gen_configured():
            yield (
                "生图功能未配置。请在项目根目录 .env 设置 IMAGE_GEN_MODEL（Seedream 接入点）"
                "与 LLM_API_KEY 后重启后端。"
            )
            return

        owner_id = getattr(context, "owner_id", "") if context else ""
        if not (owner_id or "").strip():
            yield "未登录或身份无效，无法生图与保存产物。"
            return

        # 先占 inflight；限流按最终出图张数在载入参考图后计费
        try:
            acquire_inflight(owner_id, "assistant:image_gen")
        except HTTPException as exc:
            yield str(exc.detail or "生图请求过于频繁，请稍后再试")
            return

        rate_charged = False
        try:
            yield "正在理解需求" + ("与参考图" if file_ids else "") + "…\n"
            # 让出事件循环，便于客户端 Abort 取消本任务
            await asyncio.sleep(0)

            refs: list[tuple[bytes, str]] = []
            skipped: list[str] = []
            truncated = False
            db = getattr(context, "db", None) if context else None
            if db is not None and file_ids:
                result = await db.execute(
                    select(UploadedFile).where(
                        UploadedFile.id.in_(file_ids),
                        UploadedFile.owner_id == owner_id,
                    )
                )
                records = list(result.scalars().all())
                by_id = {r.id: r for r in records}
                ordered = [by_id[fid] for fid in file_ids if fid in by_id]

                total_ref_bytes = 0
                for rec in ordered:
                    ct = (rec.content_type or "").lower()
                    name = rec.filename or ""
                    is_image = ct.startswith("image/") or name.lower().endswith(
                        (".png", ".jpg", ".jpeg", ".webp", ".gif")
                    )
                    if not is_image:
                        continue
                    if len(refs) >= _MAX_REF_IMAGES:
                        truncated = True
                        skipped.append(f"「{name or rec.id}」（超过载入上限）")
                        continue
                    try:
                        data = minio_service.download_bytes(rec.object_key)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "[image_gen_tool] download ref %s failed: %s", rec.id, exc
                        )
                        skipped.append(f"「{name or rec.id}」（下载失败）")
                        continue
                    if not data:
                        skipped.append(f"「{name or rec.id}」（空文件）")
                        continue
                    if not looks_like_image(data):
                        # P2：坏图跳过，不整单 abort
                        skipped.append(f"「{name or rec.id}」（不是有效图片）")
                        continue
                    if len(data) > _MAX_REF_BYTES:
                        skipped.append(
                            f"「{name or rec.id}」（超过 {_MAX_REF_BYTES // 1024 // 1024}MB）"
                        )
                        continue
                    if total_ref_bytes + len(data) > _MAX_REF_TOTAL_BYTES:
                        skipped.append(f"「{name or rec.id}」（合计体积超限）")
                        truncated = True
                        continue
                    refs.append((data, name))
                    total_ref_bytes += len(data)

            if file_ids and not refs:
                msg = "未能加载可用参考图。"
                if skipped:
                    msg += " 跳过：" + "；".join(skipped[:5])
                msg += " 请重新上传图片后再试，本次未改为纯文生图，以免结果偏离预期。"
                yield msg
                return

            if truncated or skipped:
                tips = []
                if truncated:
                    tips.append(f"参考图过多，仅处理前 {len(refs)} 张（载入上限 {_MAX_REF_IMAGES}）")
                if skipped:
                    tips.append("已跳过：" + "；".join(skipped[:6]))
                yield "；".join(tips) + "。\n"

            # 方案 A：分别出图张数封顶
            split_capped = False
            if len(refs) > MAX_SPLIT_I2I:
                yield (
                    f"单次最多分别图生图 {MAX_SPLIT_I2I} 张，本次将处理前 {MAX_SPLIT_I2I} 张"
                    f"（共识别 {len(refs)} 张）。\n"
                )
                refs = refs[:MAX_SPLIT_I2I]
                split_capped = True

            if not user_text and not refs:
                yield "请描述要生成的图片内容，或上传参考图后再使用「生成图片」。"
                return

            # P1：按实际出图张数占用限流；多图拆分另计更严配额
            gen_cost = max(1, len(refs) if refs else 1)
            try:
                if len(refs) > 1:
                    check_rate_limit(owner_id, "assistant:image_gen_split", cost=1)
                check_rate_limit(owner_id, "assistant:image_gen", cost=gen_cost)
                rate_charged = True
            except HTTPException as exc:
                yield str(exc.detail or "请求过于频繁，请稍后再试")
                return

            history = (getattr(context, "history", None) or []) if context else []
            history_snippet = ""
            if history:
                recent = history[-4:]
                history_snippet = " | ".join(
                    f"{(m.get('role') if isinstance(m, dict) else '')}: "
                    f"{((m.get('content') if isinstance(m, dict) else '') or '')[:80]}"
                    for m in recent
                )

            def _publish_partial(
                arts: list[dict],
                prompts: list[str],
                *,
                failed: int = 0,
                partial: bool = False,
            ) -> None:
                """每成功一张就刷新 result，超时/取消时仍可挂载已生成产物。"""
                self.result = ToolResult(
                    data={
                        "mode": "i2i" if refs else "t2i",
                        "prompt": prompts[0] if len(prompts) == 1 else prompts,
                        "ref_count": len(refs),
                        "output_count": len(arts),
                        "failed_count": failed,
                        "partial": partial,
                        "split_capped": split_capped,
                    },
                    artifacts=list(arts),
                    next_action="view",
                )

            try:
                mode = "图生图" if refs else "文生图"
                artifacts_out: list[dict] = []
                prompt_summaries: list[str] = []
                failed_count = 0

                if len(refs) <= 1:
                    await asyncio.sleep(0)
                    prompt = await refine_image_prompt(
                        user_text=user_text,
                        reference_images=refs or None,
                        history_snippet=history_snippet,
                    )
                    prompt = sanitize_image_prompt(prompt, max_len=800)
                    if not prompt:
                        yield "提示词无效，无法生图。"
                        return
                    yield f"提示词已整理，开始{mode}…\n"
                    await asyncio.sleep(0)
                    image_bytes = await generate_image(
                        prompt=prompt,
                        reference_images=refs or None,
                        size=size,
                    )
                    artifact = save_generated_image(image_bytes, owner_id=owner_id)
                    if db is not None:
                        await register_artifact(db, str(artifact["name"]), owner_id)
                    artifacts_out.append(
                        {
                            "name": artifact["name"],
                            "size": artifact["size"],
                            "url": artifact["url"],
                            "object_key": artifact.get("object_key") or "",
                            "content_type": artifact.get("content_type") or "image/png",
                        }
                    )
                    prompt_summaries.append(prompt)
                    _publish_partial(artifacts_out, prompt_summaries)
                else:
                    yield f"检测到 {len(refs)} 张参考图，将分别图生图（共 {len(refs)} 张结果）…\n"
                    planned, from_model = await plan_per_image_prompts(
                        user_text=user_text,
                        reference_images=refs,
                        history_snippet=history_snippet,
                    )
                    if len(planned) != len(refs):
                        planned = [
                            (
                                f"{user_text}\n（仅处理第 {i + 1}/{len(refs)} 张参考图）"
                                if user_text
                                else f"根据第 {i + 1} 张参考图改图"
                            )
                            for i in range(len(refs))
                        ]
                        from_model = False

                    for i, (ref, planned_prompt) in enumerate(zip(refs, planned)):
                        await asyncio.sleep(0)
                        label = ref[1] or f"image_{i + 1}"
                        yield f"正在生成第 {i + 1}/{len(refs)} 张（参考：{label}）…\n"
                        try:
                            # 即使 from_model，也必须 sanitize，禁止裸提示词直达 Seedream
                            raw_prompt = (planned_prompt or "").strip()
                            if from_model and raw_prompt:
                                prompt = sanitize_image_prompt(raw_prompt, max_len=800)
                                if not prompt:
                                    prompt = await refine_image_prompt(
                                        user_text=raw_prompt or user_text,
                                        reference_images=[ref],
                                        history_snippet="",
                                    )
                            else:
                                prompt = await refine_image_prompt(
                                    user_text=planned_prompt,
                                    reference_images=[ref],
                                    history_snippet="",
                                )
                            prompt = sanitize_image_prompt(prompt, max_len=800)
                            if not prompt:
                                raise ImageGenError("提示词无效，已跳过该张")
                            image_bytes = await generate_image(
                                prompt=prompt,
                                reference_images=[ref],
                                size=size,
                            )
                            artifact = save_generated_image(image_bytes, owner_id=owner_id)
                            if db is not None:
                                await register_artifact(db, str(artifact["name"]), owner_id)
                            artifacts_out.append(
                                {
                                    "name": artifact["name"],
                                    "size": artifact["size"],
                                    "url": artifact["url"],
                                    "object_key": artifact.get("object_key") or "",
                                    "content_type": artifact.get("content_type") or "image/png",
                                }
                            )
                            prompt_summaries.append(prompt)
                            _publish_partial(
                                artifacts_out, prompt_summaries, failed=failed_count, partial=True
                            )
                            yield f"第 {i + 1}/{len(refs)} 张完成：{artifact['name']}\n"
                        except ImageGenError as exc:
                            failed_count += 1
                            logger.warning(
                                "[image_gen_tool] ref %s/%s failed: %s",
                                i + 1,
                                len(refs),
                                exc,
                            )
                            yield f"第 {i + 1}/{len(refs)} 张失败：{exc}\n"
                            _publish_partial(
                                artifacts_out, prompt_summaries, failed=failed_count, partial=True
                            )
                        except Exception:  # noqa: BLE001
                            failed_count += 1
                            logger.exception(
                                "[image_gen_tool] ref %s/%s unexpected error",
                                i + 1,
                                len(refs),
                            )
                            yield f"第 {i + 1}/{len(refs)} 张失败，已跳过。\n"
                            _publish_partial(
                                artifacts_out, prompt_summaries, failed=failed_count, partial=True
                            )

                    if not artifacts_out:
                        yield "多图图生图全部失败，请稍后重试或减少参考图后重试。"
                        self.result = None
                        return

                _publish_partial(
                    artifacts_out, prompt_summaries, failed=failed_count, partial=False
                )
                names = "、".join(a["name"] for a in artifacts_out)
                if len(artifacts_out) == 1 and failed_count == 0:
                    prompt_line = (
                        f"提示词：{prompt_summaries[0][:200]}"
                        f"{'…' if len(prompt_summaries[0]) > 200 else ''}"
                    )
                else:
                    bits = []
                    for idx, p in enumerate(prompt_summaries):
                        bits.append(
                            f"提示词{idx + 1}：{p[:120]}{'…' if len(p) > 120 else ''}"
                        )
                    prompt_line = "\n".join(bits) if bits else "提示词：（无）"
                # P3：部分成功文案
                if failed_count > 0:
                    status_line = (
                        f"{'图生图' if refs else '文生图'}部分完成："
                        f"成功 {len(artifacts_out)} 张，失败 {failed_count} 张。"
                    )
                else:
                    status_line = (
                        f"{'图生图' if refs else '文生图'}已完成（共 {len(artifacts_out)} 张）。"
                    )
                lines = [
                    status_line,
                    prompt_line,
                    f"参考图：{len(refs)} 张" if refs else "参考图：无（纯文生图）",
                    f"请查看下方预览或下载图片（{names}）。",
                ]
                text = "\n".join(lines)
                for i in range(0, len(text), 40):
                    yield text[i : i + 40]
            except asyncio.CancelledError:
                raise
            except ImageGenError as exc:
                logger.warning("[image_gen_tool] business error: %s", exc)
                yield str(exc)
            except Exception:  # noqa: BLE001
                logger.exception("[image_gen_tool] unexpected error")
                yield "生图失败，请稍后重试。"
        except asyncio.CancelledError:
            raise
        finally:
            release_inflight(owner_id, "assistant:image_gen")
            if not rate_charged:
                pass


class AttendanceTool(BaseTool):
    """考勤查询 / 分析：一律经 AttendanceFacade，不直连 Query。"""

    name = "attendance_tool"
    description = (
        "出勤洞察（权限硬约束）：员工仅本人今日/本月；"
        "部门经理可团队今日与本月团队；HR/管理员可可见范围全员。不走 OA 审批。"
    )

    params_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "description": "today|summary|trend|events|stats|makeup|daily",
            },
            "question": {"type": "string", "description": "用户原话"},
            "month": {"type": "string", "description": "YYYY-MM"},
            "day": {"type": "string", "description": "YYYY-MM-DD"},
            "scope": {"type": "string", "description": "self|team|org"},
            "role": {"type": "string", "description": "体验角色，由执行器注入时可忽略"},
        },
    }

    async def run(self, params: dict) -> AsyncIterator[str]:
        from app.agents.base import ToolContext, ToolResult
        from app.services.attendance_facade import AttendanceFacade

        ctx: ToolContext | None = params.get("_ctx")
        owner_id = (ctx.owner_id if ctx else "") or ""
        db = ctx.db if ctx else None
        if not owner_id or db is None:
            yield "无法识别登录身份，请刷新后重试。"
            return

        role = (ctx.role if ctx else "") or None
        # 禁止从 LLM/tool params 读取 role 提权
        try:
            facade = AttendanceFacade(db, owner_id, role=role)
            payload = await facade.handle_agent_action(
                action=params.get("action"),
                month=params.get("month"),
                day=params.get("day"),
                scope=params.get("scope"),
                question=params.get("question") or "",
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("[attendance_tool] failed")
            # 不向客户端回传原始异常（可能含库表/路径等内部信息）
            yield "考勤查询失败，请稍后重试。"
            return

        summary = str(payload.get("summary") or "考勤查询完成")
        insights = payload.get("insights") or []
        # 团队今日 / 上班类别：summary 已含清单；insights 作短补充
        lines = [summary]
        if payload.get("action") not in {"team_today", "team_insight", "checkin_category"}:
            for tip in insights[:5]:
                lines.append(f"· {tip}")
        elif insights:
            lines.append("——")
            for tip in insights[:4]:
                lines.append(f"· {tip}")
        links = payload.get("links") or []
        if links:
            lines.append("可前往「考勤中心」查看详情。")
        text = "\n".join(lines)
        self.result = ToolResult(full_text=text, data=payload, next_action="open_attendance")
        for i in range(0, len(text), 48):
            yield text[i : i + 48]


def register_default_tools() -> None:
    from app.agents.base import get_registry
    from app.agents.cross_agent_tools import AgentRouterTool, BrowserTool, ExcelTool, RagTool

    registry = get_registry()
    for tool in (
        ChatTool(),
        SummaryTool(),
        TranslateTool(),
        PptTool(),
        DocumentTool(),
        ImageGenTool(),
        RagTool(),
        BrowserTool(),
        ExcelTool(),
        AttendanceTool(),
        AgentRouterTool(),
    ):
        registry.register(tool)