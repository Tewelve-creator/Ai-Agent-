import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_owner_id, require_perm
from app.core.config import get_settings
from app.core.rate_limit import check_rate_limit
from app.db.session import get_db
from app.services import llm_service
from app.services.artifact_registry import register_artifact, verify_artifact_owner
from app.services.ppt_service import (
    _emergency_slide_image,
    _is_closing,
    _is_toc,
    build_outline_from_reference,
    build_ppt_from_outline,
    generate_outline,
    generate_speaker_notes,
    illustrate_outline,
    illustrate_single_slide,
    read_ppt_image_bytes,
    resolve_style,
    upload_ppt_artifact,
)
from app.utils.errors import public_message
from app.utils.paths import safe_generated_path

logger = logging.getLogger("ppt")

router = APIRouter(dependencies=[Depends(require_perm("agent:ppt"))])

MAX_PPT_PAGES = 30
MAX_REFERENCE_CHARS = 8000
MAX_OUTLINE_SLIDES = 30


class OutlineRequest(BaseModel):
    title: str = Field(..., min_length=2, description="PPT 主题，至少 2 个字符")
    pages: int = Field(8, ge=3, le=30, description="页数 3-30")
    style: str = "科技蓝"
    reference_text: str = ""
    # brief=仅要点；detailed=要点+每页详细正文（默认）
    detail_level: str = "detailed"

    @field_validator("pages")
    @classmethod
    def clamp_pages(cls, v: int) -> int:
        return max(3, min(v, MAX_PPT_PAGES))

    @field_validator("reference_text")
    @classmethod
    def clamp_reference(cls, v: str) -> str:
        return v[:MAX_REFERENCE_CHARS] if v else ""

    @field_validator("detail_level")
    @classmethod
    def clamp_detail(cls, v: str) -> str:
        return "brief" if (v or "").strip().lower() == "brief" else "detailed"


class GenerateRequest(BaseModel):
    title: str = Field(..., min_length=2, description="PPT 主题，至少 2 个字符")
    pages: int = Field(8, ge=3, le=30, description="页数 3-30")
    style: str = "科技蓝"
    outline: dict | None = None
    bullets: list[str] = Field(default_factory=list)
    with_images: bool = Field(True, description="导出时自动配图，失败使用本地兜底图")
    reference_text: str = ""

    @field_validator("pages")
    @classmethod
    def clamp_pages(cls, v: int) -> int:
        return max(3, min(v, MAX_PPT_PAGES))

    @field_validator("reference_text")
    @classmethod
    def clamp_reference(cls, v: str) -> str:
        return v[:MAX_REFERENCE_CHARS] if v else ""


class IllustrateRequest(BaseModel):
    """自动配图：按大纲为内容页匹配插图（第二阶段 PPT 自动生成能力）。"""

    title: str = ""
    style: str = "科技蓝"
    slides: list[dict] = Field(default_factory=list)
    outline: dict | None = None

    @field_validator("slides")
    @classmethod
    def clamp_slides(cls, v: list) -> list:
        if not isinstance(v, list):
            return []
        return v[:MAX_OUTLINE_SLIDES]


class NotesRequest(BaseModel):
    """单页演讲备注生成。"""

    title: str = Field("", description="整份演示主题")
    style: str = "科技蓝"
    page: int = Field(1, ge=1, le=30)
    total: int = Field(1, ge=1, le=30)
    slide_title: str = ""
    bullets: list[str] = Field(default_factory=list)
    content: str = ""

    @field_validator("bullets")
    @classmethod
    def clamp_bullets(cls, v: list) -> list:
        if not isinstance(v, list):
            return []
        return [str(x).strip() for x in v if str(x).strip()][:12]

    @field_validator("content")
    @classmethod
    def clamp_content(cls, v: str) -> str:
        return (v or "")[:2000]

    @field_validator("slide_title")
    @classmethod
    def clamp_slide_title(cls, v: str) -> str:
        return (v or "")[:200]


class IllustrateSlideRequest(BaseModel):
    """单页配图（素材推荐换图），不受整册 outline 的 index=0 跳过逻辑影响。"""

    title: str = Field("", description="整份演示主题，用于配图检索上下文")
    style: str = "科技蓝"
    page: int = Field(1, ge=1, le=30)
    slide: dict = Field(default_factory=dict)
    exclude_urls: list[str] = Field(default_factory=list)
    refresh: bool = True

    @field_validator("exclude_urls")
    @classmethod
    def clamp_exclude(cls, v: list) -> list:
        if not isinstance(v, list):
            return []
        return [str(x).strip() for x in v if str(x).strip()][:20]


def _clamp_outline(outline: dict) -> dict:
    slides = outline.get("slides") or []
    if not isinstance(slides, list):
        slides = []
    if len(slides) > MAX_OUTLINE_SLIDES:
        outline = {**outline, "slides": slides[:MAX_OUTLINE_SLIDES]}
    return outline


@router.get("/config")
async def ppt_config():
    """PPT Agent 专用模型配置（与 AI 办公助手 LLM 分离）。"""
    s = get_settings()
    model = (s.ppt_llm_model or "").strip()
    if model.startswith("ep-"):
        label = f"火山方舟 · {model}"
    elif model:
        label = model
    else:
        label = "未配置（请在 .env 设置 PPT_LLM_MODEL）"
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "ppt_llm_model": model,
            "ppt_model_label": label,
            "ppt_llm_configured": llm_service.ppt_llm_configured(),
            "assistant_llm_model": (s.llm_model or "").strip(),
        },
    }


@router.post("/outline")
async def create_outline(
    body: OutlineRequest,
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "ppt:outline")
    if not body.title.strip():
        raise HTTPException(status_code=400, detail="主题不能为空")
    try:
        if llm_service.ppt_llm_configured():
            outline = await generate_outline(
                body.title,
                body.pages,
                body.style,
                body.reference_text,
                detail_level=body.detail_level,
            )
        else:
            raise RuntimeError("PPT 专用模型未配置")
    except Exception as exc:
        logger.warning("PPT outline fallback: %s", exc)
        from app.services.ppt_service import _fallback_slides

        outline = {
            "title": body.title,
            "subtitle": "AI Agent 自动生成（降级大纲）",
            "slides": _fallback_slides(body.title, body.pages),
            "warning": "大纲生成使用降级模板，请检查 .env 中 PPT_LLM_MODEL 与 LLM_API_KEY",
        }
    return {"code": 0, "message": "ok", "data": outline}


@router.post("/notes")
async def create_speaker_notes(
    body: NotesRequest,
    owner_id: str = Depends(get_owner_id),
):
    """为当前页生成演讲备注。"""
    check_rate_limit(owner_id, "ppt:notes")
    try:
        notes = await generate_speaker_notes(
            deck_title=body.title.strip() or "演示文稿",
            page=body.page,
            total=body.total,
            slide_title=body.slide_title.strip(),
            bullets=body.bullets,
            content=body.content,
            style=body.style,
        )
    except Exception as exc:
        logger.warning("PPT notes failed: %s", exc)
        tip = (body.bullets[0] if body.bullets else body.slide_title) or "本页重点"
        notes = (
            f"针对「{body.slide_title or '本页'}」：先点出核心结论——{tip}；"
            "再用 1～2 个要点展开；最后用一句话衔接下页。"
        )[:500]
    return {
        "code": 0,
        "message": "ok",
        "data": {"notes": notes, "page": body.page},
    }


@router.post("/illustrate")
async def illustrate_ppt(
    body: IllustrateRequest,
    owner_id: str = Depends(get_owner_id),
):
    """自动配图：为大纲内容页生成/匹配配图，供预览与导出嵌入。"""
    check_rate_limit(owner_id, "ppt:illustrate")
    outline = body.outline or {
        "title": body.title or "演示文稿",
        "slides": body.slides,
    }
    if not (outline.get("slides") or body.slides):
        raise HTTPException(status_code=400, detail="请先生成大纲后再配图")
    if body.slides and not outline.get("slides"):
        outline = {**outline, "slides": body.slides}
    if body.title and not outline.get("title"):
        outline = {**outline, "title": body.title}

    outline = _clamp_outline(outline)
    try:
        data = await illustrate_outline(
            outline,
            style=body.style,
            deck_title=body.title or str(outline.get("title") or ""),
        )
    except Exception as exc:
        logger.warning("自动配图失败，返回降级结果: %s", exc)
        # 降级：返回原大纲并提示用户，避免前端完全失败
        return {
            "code": 0,
            "message": "ok",
            "warning": "自动配图失败，请稍后重试或检查网络",
            "data": {
                "title": outline.get("title"),
                "subtitle": outline.get("subtitle"),
                "slides": outline.get("slides") or [],
                "illustrated_count": 0,
                "web_count": 0,
                "generated_count": 0,
                "style": body.style,
            },
        }

    return {
        "code": 0,
        "message": "ok",
        "data": {
            "title": data.get("title"),
            "subtitle": data.get("subtitle"),
            "slides": data.get("slides") or [],
            "illustrated_count": data.get("illustrated_count") or 0,
            "web_count": data.get("web_count") or 0,
            "generated_count": data.get("generated_count") or 0,
            "style": data.get("style"),
        },
    }


@router.post("/illustrate-slide")
async def illustrate_one_slide(
    body: IllustrateSlideRequest,
    owner_id: str = Depends(get_owner_id),
):
    """单页配图/换图：用于素材推荐，支持排除已用图源并刷新种子。"""
    check_rate_limit(owner_id, "ppt:illustrate")
    if not body.slide:
        raise HTTPException(status_code=400, detail="请提供幻灯片内容")
    try:
        image = await illustrate_single_slide(
            body.slide,
            page=body.page,
            style=body.style,
            exclude_urls=body.exclude_urls,
            refresh=body.refresh,
            deck_title=body.title or str(body.slide.get("deck_title") or ""),
        )
    except Exception as exc:
        logger.warning("单页配图失败: %s", exc)
        image = None
    if not image:
        stitle = str(body.slide.get("title") or "").strip()
        idx = max(0, body.page - 1)
        total = max(body.page, idx + 1)
        if idx == 0 or _is_toc(stitle, idx) or _is_closing(stitle, idx, total):
            return {
                "code": 0,
                "message": "ok",
                "warning": "封面、目录与结尾页不支持配图",
                "data": {"image": None, "page": body.page},
            }
        image = _emergency_slide_image(
            body.slide,
            index=idx,
            style=body.style,
            refresh=body.refresh,
            deck_title=body.title or str(body.slide.get("deck_title") or ""),
        )
        return {
            "code": 0,
            "message": "ok",
            "warning": "联网配图失败，已使用本地插画",
            "data": {"image": image, "page": body.page},
        }
    return {
        "code": 0,
        "message": "ok",
        "data": {"image": image, "page": body.page},
    }


@router.post("/generate")
async def generate_ppt(
    body: GenerateRequest,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "ppt:generate")
    if not body.title.strip() and not body.outline:
        raise HTTPException(status_code=400, detail="请提供主题或大纲")

    outline = body.outline
    if not outline:
        reference_text = (body.reference_text or "").strip()
        if reference_text:
            outline = None
            if llm_service.llm_configured():
                try:
                    outline = await generate_outline(
                        body.title,
                        body.pages,
                        body.style,
                        reference_text,
                    )
                except Exception as exc:
                    logger.warning("PPT outline LLM fallback: %s", exc)
            if not outline:
                outline = build_outline_from_reference(body.title, body.pages, reference_text)
        elif body.bullets:
            outline = {
                "title": body.title,
                "subtitle": "AI Agent 自动生成",
                "slides": [
                    {"title": body.title, "bullets": ["AI Agent 智能自动化办公系统"]},
                    {"title": "核心内容", "bullets": body.bullets[:20]},
                ],
            }
        else:
            try:
                outline = await generate_outline(body.title, body.pages, body.style)
            except Exception:
                from app.services.ppt_service import _fallback_slides

                outline = {
                    "title": body.title,
                    "subtitle": "AI Agent 自动生成",
                    "slides": _fallback_slides(body.title, body.pages),
                }

    outline = _clamp_outline(outline)
    # 与助手共用：统一为 bullets 结构，再按主题方案构建
    from app.services.ppt_service import _normalize_slides

    slides = outline.get("slides") or []
    if not isinstance(slides, list):
        slides = []
    pages = max(len(slides), body.pages or 1)
    outline = {
        **outline,
        "title": outline.get("title") or body.title,
        "subtitle": outline.get("subtitle") or "AI Agent 智能自动化办公系统",
        "slides": _normalize_slides(slides, pages, outline.get("title") or body.title or "演示文稿"),
    }

    notes_warnings: list[str] = []
    if body.with_images:
        try:
            illustrated = await illustrate_outline(outline, style=resolve_style(body.style), deck_title=outline.get("title"))
            if isinstance(illustrated, dict):
                outline["slides"] = illustrated.get("slides", outline["slides"])
                if illustrated.get("illustrated_count", 0) < len(
                    [s for i, s in enumerate(outline["slides"]) if not (i == 0 or _is_toc(s.get("title", ""), i) or _is_closing(s.get("title", ""), i, len(outline["slides"])))]
                ):
                    notes_warnings.append("部分页面未匹配到合适配图，已使用本地兜底图")
        except Exception as exc:
            logger.warning("PPT 自动配图失败，使用兜底图: %s", exc)
            notes_warnings.append("自动配图失败，已使用本地兜底图")

    try:
        path, build_warnings = build_ppt_from_outline(outline, resolve_style(body.style))
        notes_warnings.extend(build_warnings or [])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=public_message(exc, category="ppt")) from exc

    artifact: dict[str, str] | None = None
    try:
        artifact = upload_ppt_artifact(path)
    except Exception:
        artifact = {"name": path.name, "url": f"/api/v1/ppt/download/{path.name}"}

    await register_artifact(db, path.name, owner_id)

    task_id = f"task_{uuid.uuid4().hex[:10]}"
    data_out: dict = {
        "task_id": task_id,
        "agent": "ppt_agent",
        "status": "success",
        "output": {"title": outline.get("title"), "pages": len(outline.get("slides") or [])},
        "artifacts": [artifact],
        "next_action": None,
        "download_url": artifact.get("url"),
        "filename": path.name,
    }
    if notes_warnings:
        data_out["warning"] = "；".join(notes_warnings[:5])
        data_out["notes_warnings"] = notes_warnings
    return {
        "code": 0,
        "message": "ok",
        "data": data_out,
    }


@router.get("/image/{filename}")
async def download_ppt_image(
    filename: str,
    owner_id: str = Depends(get_owner_id),
):
    """下载自动配图产物（generated/ppt_images 或 MinIO 回退）。"""
    safe = Path(filename).name
    if safe != filename or ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=404, detail="文件不存在")
    data = read_ppt_image_bytes(safe)
    if not data:
        raise HTTPException(status_code=404, detail="文件不存在")
    return Response(content=data, media_type="image/png")


@router.get("/download/{filename}")
async def download_ppt(
    filename: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    try:
        await verify_artifact_owner(db, filename, owner_id)
        path = safe_generated_path(filename)
    except PermissionError:
        raise HTTPException(status_code=404, detail="文件不存在") from None
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="文件不存在") from None
    return FileResponse(
        path=path,
        filename=path.name,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )
