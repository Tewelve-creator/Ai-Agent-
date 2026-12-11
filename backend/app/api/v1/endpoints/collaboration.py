"""Member-scoped shared boards, discussion and optimistic task updates."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import secrets
from uuid import uuid4
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_owner_id, normalize_owner_id, owner_id_for_phone, require_perm
from app.core.owner_ticket import verify_owner_ticket
from app.db.session import SessionLocal, get_db
from app.models.collaboration import SharedSpace, SharedMember, SharedTask, SharedDocument, SharedSpreadsheet, SharedDocumentVersion, SharedSpreadsheetVersion, SharedAsset, SharedMilestone, SharedMessage, SharedLink
from app.services import minio_service
from app.services import collaboration_realtime
from app.utils.paths import sanitize_filename

router = APIRouter(dependencies=[Depends(require_perm("home:view"))])
# 浏览器 WebSocket 无法附带鉴权 Header，实时通道改由 query 票据在端点内校验。
realtime_router = APIRouter()
MAX_SHARED_ASSET_BYTES = 50 * 1024 * 1024


class SpaceBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=4000)
    display_name: str = Field(min_length=1, max_length=80)

    @field_validator("name", "display_name")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("名称不能为空")
        return value.strip()


class JoinBody(BaseModel):
    code: str = Field(min_length=10, max_length=80)
    display_name: str = Field(min_length=1, max_length=80)


class TaskBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10000)
    assignee_id: str = Field(default="", max_length=36)
    due_date: str = ""
    status: Literal["todo", "doing"] = "todo"

    @field_validator("title")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("任务标题不能为空")
        return value.strip()

    @field_validator("due_date")
    @classmethod
    def valid_date(cls, value):
        return date.fromisoformat(value).isoformat() if value else ""


class UpdateTaskBody(TaskBody):
    status: Literal["todo", "doing", "review", "done"]
    version: int = Field(ge=1)


class SubmitBody(BaseModel):
    summary: str = Field(min_length=1, max_length=4000)

    @field_validator("summary")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("请填写交付说明")
        return value.strip()


class ReviewBody(BaseModel):
    approved: bool
    comment: str = Field(default="", max_length=4000)


class MessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    task_id: str = Field(default="", max_length=36)
    document_id: str = Field(default="", max_length=36)


class DocumentBody(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=50000)

    @field_validator("title")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("文档标题不能为空")
        return value.strip()


class UpdateDocumentBody(DocumentBody):
    version: int = Field(ge=1)


class RestoreVersionBody(BaseModel):
    version: int = Field(ge=1)


class SpreadsheetBody(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    data: str = Field(default="{}", max_length=100000)

    @field_validator("title")
    @classmethod
    def spreadsheet_title(cls, value):
        if not value.strip():
            raise ValueError("表格名称不能为空")
        return value.strip()


class MilestoneBody(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    due_date: str = ""

    @field_validator("title")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("里程碑名称不能为空")
        return value.strip()

    @field_validator("due_date")
    @classmethod
    def valid_date(cls, value):
        return date.fromisoformat(value).isoformat() if value else ""


class MilestoneStatusBody(BaseModel):
    status: Literal["todo", "doing", "done"]


class RoleBody(BaseModel):
    role: Literal["editor", "viewer"]


class LinkBody(BaseModel):
    source_type: Literal["task", "milestone", "document", "spreadsheet", "asset"]
    source_id: str = Field(min_length=1, max_length=36)
    target_type: Literal["task", "milestone", "document", "spreadsheet", "asset"]
    target_id: str = Field(min_length=1, max_length=36)
    relation: Literal["related", "delivers", "depends_on", "references"] = "related"
    note: str = Field(default="", max_length=300)


class DirectMemberBody(BaseModel):
    phone: str = Field(min_length=11, max_length=11)
    display_name: str = Field(default="", max_length=80)
    role: Literal["editor", "viewer"] = "editor"

    @field_validator("phone")
    @classmethod
    def valid_phone(cls, value):
        phone = value.strip()
        if not phone.isdigit() or len(phone) != 11 or not phone.startswith("1"):
            raise ValueError("请输入 11 位手机号")
        return phone


def as_dict(row, fields):
    return {key: getattr(row, key) for key in fields.split()}


async def access(db, sid, uid, *, write=False, manage=False):
    # Lock the space for writes so membership removal cannot race a write in PostgreSQL.
    query = select(SharedSpace).where(SharedSpace.id == sid)
    if write or manage:
        query = query.with_for_update()
    space = await db.scalar(query)
    member = await db.scalar(select(SharedMember).where(
        SharedMember.space_id == sid, SharedMember.owner_id == uid))
    if not space or not member:
        raise HTTPException(404, "空间不存在或你已不在成员中")
    if manage and space.owner_id != uid:
        raise HTTPException(403, "只有空间负责人可以管理成员和邀请")
    if write and member.role == "viewer":
        raise HTTPException(403, "你是只读成员，不能修改内容")
    return space, member


def log(db, sid, author, content, task_id="", kind="event"):
    db.add(SharedMessage(space_id=sid, author=author, content=content, task_id=task_id, kind=kind))


async def assignee_check(db, sid, uid):
    if uid and not await db.scalar(select(SharedMember.id).where(
        SharedMember.space_id == sid, SharedMember.owner_id == uid)):
        raise HTTPException(400, "负责人必须是当前空间成员")


async def task_in_space(db, sid, tid):
    task = await db.scalar(select(SharedTask).where(SharedTask.id == tid, SharedTask.space_id == sid))
    if not task:
        raise HTTPException(404, "任务不存在")
    return task


async def document_in_space(db, sid, did):
    document = await db.scalar(select(SharedDocument).where(
        SharedDocument.id == did, SharedDocument.space_id == sid))
    if not document:
        raise HTTPException(404, "协作文档不存在")
    return document


async def spreadsheet_in_space(db, sid, sheet_id):
    sheet = await db.scalar(select(SharedSpreadsheet).where(
        SharedSpreadsheet.id == sheet_id, SharedSpreadsheet.space_id == sid))
    if not sheet:
        raise HTTPException(404, "协作表格不存在")
    return sheet


async def project_item_exists(db, sid: str, item_type: str, item_id: str) -> bool:
    """Keep graph links inside one workspace and never point at deleted records."""
    model_by_type = {
        "task": SharedTask,
        "milestone": SharedMilestone,
        "document": SharedDocument,
        "spreadsheet": SharedSpreadsheet,
        "asset": SharedAsset,
    }
    model = model_by_type[item_type]
    return bool(await db.scalar(select(model.id).where(model.id == item_id, model.space_id == sid)))


@realtime_router.websocket("/{sid}/documents/{did}/ws")
async def document_realtime_ws(
    websocket: WebSocket,
    sid: str,
    did: str,
    owner_id: str = Query(...),
    ticket: str = Query(...),
    display_name: str = Query(""),
):
    """Yjs CRDT 更新中继和文档在线成员状态。"""
    try:
        uid = normalize_owner_id(owner_id)
    except HTTPException:
        await websocket.close(code=4401)
        return
    if not verify_owner_ticket(uid, ticket):
        await websocket.close(code=4401)
        return
    async with SessionLocal() as db:
        member = await db.scalar(select(SharedMember).where(
            SharedMember.space_id == sid, SharedMember.owner_id == uid))
        document = await db.scalar(select(SharedDocument).where(
            SharedDocument.space_id == sid, SharedDocument.id == did))
        if not member or not document:
            await websocket.close(code=4404)
            return
        can_write = member.role != "viewer"
        initial_content = document.content
        initial_title = document.title
        version = document.version

    await websocket.accept()
    room_key = f"{sid}:{did}"
    name = (display_name or member.name or "协作成员").strip()[:80]
    peer_id = ""
    try:
        peer_id, peers, snapshot, bootstrap = await collaboration_realtime.join(room_key, uid, name, websocket)
        await websocket.send_json({
            "type": "welcome", "peer_id": peer_id, "peers": peers, "bootstrap": bootstrap,
            "content": initial_content if bootstrap else "", "title": initial_title,
            "version": version, "can_write": can_write,
        })
        if snapshot:
            await websocket.send_bytes(snapshot)
        if not bootstrap:
            await collaboration_realtime.request_snapshot(room_key, peer_id)
        await collaboration_realtime.publish_presence(room_key, peer_id, "join")
        while True:
            packet = await websocket.receive()
            if packet.get("bytes") is not None:
                if can_write:
                    await collaboration_realtime.publish_binary(room_key, peer_id, packet["bytes"])
                continue
            raw = packet.get("text")
            if not raw:
                continue
            payload = json.loads(raw)
            kind = str(payload.get("type") or "")
            if kind == "state" and can_write:
                await collaboration_realtime.begin_snapshot(room_key, peer_id)
            elif kind == "editing":
                await collaboration_realtime.publish_presence(room_key, peer_id, "editing")
            elif kind == "idle":
                await collaboration_realtime.publish_presence(room_key, peer_id, "idle")
            elif kind == "title" and can_write:
                title = str(payload.get("title") or "").strip()[:160]
                if title:
                    async with SessionLocal() as write_db:
                        await write_db.execute(update(SharedDocument).where(
                            SharedDocument.id == did, SharedDocument.space_id == sid).values(title=title, updated_at=datetime.now(timezone.utc)))
                        await write_db.commit()
                    await websocket.send_json({"type": "title-saved", "title": title})
            elif kind == "checkpoint" and can_write:
                content = str(payload.get("content") or "")[:50000]
                title = str(payload.get("title") or initial_title).strip()[:160] or initial_title
                async with SessionLocal() as write_db:
                    result = await write_db.execute(update(SharedDocument).where(
                        SharedDocument.id == did, SharedDocument.space_id == sid).values(
                            title=title, content=content, version=SharedDocument.version + 1,
                            updated_at=datetime.now(timezone.utc)).returning(SharedDocument.version))
                    next_version = result.scalar_one_or_none() or version
                    write_db.add(SharedDocumentVersion(
                        space_id=sid, document_id=did, version=next_version,
                        title=title, content=content, saved_by=uid))
                    await write_db.commit()
                await websocket.send_json({"type": "checkpointed", "version": next_version})
    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
    finally:
        if peer_id:
            await collaboration_realtime.leave(room_key, peer_id)


@realtime_router.websocket("/{sid}/spreadsheets/{sheet_id}/ws")
async def spreadsheet_realtime_ws(
    websocket: WebSocket,
    sid: str,
    sheet_id: str,
    owner_id: str = Query(...),
    ticket: str = Query(...),
    display_name: str = Query(""),
):
    """协作 Excel 的 Yjs 单元格更新中继；不同单元格可并发合并。"""
    try:
        uid = normalize_owner_id(owner_id)
    except HTTPException:
        await websocket.close(code=4401)
        return
    if not verify_owner_ticket(uid, ticket):
        await websocket.close(code=4401)
        return
    async with SessionLocal() as db:
        member = await db.scalar(select(SharedMember).where(
            SharedMember.space_id == sid, SharedMember.owner_id == uid))
        sheet = await db.scalar(select(SharedSpreadsheet).where(
            SharedSpreadsheet.space_id == sid, SharedSpreadsheet.id == sheet_id))
        if not member or not sheet:
            await websocket.close(code=4404)
            return
        can_write, initial_data, initial_title, version = member.role != "viewer", sheet.data, sheet.title, sheet.version

    await websocket.accept()
    room_key, peer_id = f"sheet:{sid}:{sheet_id}", ""
    name = (display_name or member.name or "协作成员").strip()[:80]
    try:
        peer_id, peers, snapshot, bootstrap = await collaboration_realtime.join(room_key, uid, name, websocket)
        await websocket.send_json({"type": "welcome", "peer_id": peer_id, "peers": peers, "bootstrap": bootstrap,
            "data": initial_data if bootstrap else "", "title": initial_title, "version": version, "can_write": can_write})
        if snapshot:
            await websocket.send_bytes(snapshot)
        if not bootstrap:
            await collaboration_realtime.request_snapshot(room_key, peer_id)
        await collaboration_realtime.publish_presence(room_key, peer_id, "join")
        while True:
            packet = await websocket.receive()
            if packet.get("bytes") is not None:
                if can_write:
                    await collaboration_realtime.publish_binary(room_key, peer_id, packet["bytes"])
                continue
            raw = packet.get("text")
            if not raw:
                continue
            payload, kind = json.loads(raw), ""
            kind = str(payload.get("type") or "")
            if kind == "state" and can_write:
                await collaboration_realtime.begin_snapshot(room_key, peer_id)
            elif kind in {"editing", "idle"}:
                cell = str(payload.get("cell") or "")[:12] if kind == "editing" else ""
                await collaboration_realtime.publish_presence(room_key, peer_id, kind, cell)
            elif kind == "checkpoint" and can_write:
                data = str(payload.get("data") or "{}")[:100000]
                title = str(payload.get("title") or initial_title).strip()[:160] or initial_title
                async with SessionLocal() as write_db:
                    result = await write_db.execute(update(SharedSpreadsheet).where(
                        SharedSpreadsheet.id == sheet_id, SharedSpreadsheet.space_id == sid).values(
                            title=title, data=data, version=SharedSpreadsheet.version + 1,
                            updated_at=datetime.now(timezone.utc)).returning(SharedSpreadsheet.version))
                    next_version = result.scalar_one_or_none() or version
                    write_db.add(SharedSpreadsheetVersion(
                        space_id=sid, spreadsheet_id=sheet_id, version=next_version,
                        title=title, data=data, saved_by=uid))
                    await write_db.commit()
                await websocket.send_json({"type": "checkpointed", "version": next_version})
    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
    finally:
        if peer_id:
            await collaboration_realtime.leave(room_key, peer_id)


async def transition_task(db, task, status):
    result = await db.execute(update(SharedTask).where(
        SharedTask.id == task.id, SharedTask.version == task.version).values(status=status, version=task.version + 1))
    if result.rowcount != 1:
        raise HTTPException(409, "其他成员已修改此任务，请刷新后再操作")


@router.get("")
async def spaces(uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(SharedSpace).join(SharedMember).where(
        SharedMember.owner_id == uid).order_by(SharedSpace.created_at.desc()))).all()
    return [as_dict(row, "id name description owner_id") for row in rows]


@router.post("")
async def create(body: SpaceBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    space = SharedSpace(name=body.name, description=body.description, owner_id=uid,
        invite_code=secrets.token_urlsafe(18), invite_expires_at=datetime.now(timezone.utc)+timedelta(days=7))
    db.add(space)
    await db.flush()
    db.add(SharedMember(space_id=space.id, owner_id=uid, name=body.display_name.strip(), role="owner"))
    log(db, space.id, body.display_name, "创建了工作空间")
    await db.commit()
    return {"id": space.id}


@router.post("/join")
async def join(body: JoinBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    space = await db.scalar(select(SharedSpace).where(SharedSpace.invite_code == body.code.strip()).with_for_update())
    if not space or space.invite_expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        raise HTTPException(400, "邀请码无效或已过期，请联系空间负责人")
    if space.owner_id == uid:
        raise HTTPException(400, "当前账号已经是空间负责人，请让另一账号使用邀请码加入")
    member = await db.scalar(select(SharedMember).where(SharedMember.space_id == space.id, SharedMember.owner_id == uid))
    if not member:
        name = body.display_name.strip()
        if not name:
            raise HTTPException(400, "请输入成员名称")
        db.add(SharedMember(space_id=space.id, owner_id=uid, name=name, role="editor"))
        log(db, space.id, name, "加入了工作空间")
    await db.commit()
    return {"id": space.id}


@router.get("/{sid}")
async def detail(sid: str, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    space, member = await access(db, sid, uid)
    members = (await db.scalars(select(SharedMember).where(SharedMember.space_id == sid).order_by(SharedMember.name))).all()
    tasks = (await db.scalars(select(SharedTask).where(SharedTask.space_id == sid).order_by(SharedTask.created_at.desc()))).all()
    documents = (await db.scalars(select(SharedDocument).where(SharedDocument.space_id == sid).order_by(
        SharedDocument.updated_at.desc(), SharedDocument.id))).all()
    spreadsheets = (await db.scalars(select(SharedSpreadsheet).where(SharedSpreadsheet.space_id == sid).order_by(
        SharedSpreadsheet.updated_at.desc(), SharedSpreadsheet.id))).all()
    assets = (await db.scalars(select(SharedAsset).where(SharedAsset.space_id == sid).order_by(SharedAsset.created_at.desc()))).all()
    milestones = (await db.scalars(select(SharedMilestone).where(SharedMilestone.space_id == sid).order_by(
        SharedMilestone.due_date, SharedMilestone.created_at))).all()
    messages = (await db.scalars(select(SharedMessage).where(SharedMessage.space_id == sid).order_by(
        SharedMessage.created_at.desc(), SharedMessage.id).limit(100))).all()
    links = (await db.scalars(select(SharedLink).where(SharedLink.space_id == sid).order_by(
        SharedLink.created_at.desc(), SharedLink.id))).all()
    return {**as_dict(space, "id name description owner_id"), "my_role": member.role,
        "members": [as_dict(m, "owner_id name role") for m in members],
        "tasks": [as_dict(t, "id title description assignee_id status due_date version") for t in tasks],
        "documents": [as_dict(d, "id title content version created_by created_at updated_at") for d in documents],
        "spreadsheets": [as_dict(s, "id title data version created_by created_at updated_at") for s in spreadsheets],
        "assets": [as_dict(a, "id filename content_type size_bytes uploader created_at") for a in assets],
        "milestones": [as_dict(m, "id title due_date status created_by created_at") for m in milestones],
        "messages": [as_dict(m, "id author content kind task_id document_id created_at") for m in messages],
        "links": [as_dict(link, "id source_type source_id target_type target_id relation note created_by created_at") for link in links]}


@router.post("/{sid}/links")
async def create_link(sid: str, body: LinkBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    if body.source_type == body.target_type and body.source_id == body.target_id:
        raise HTTPException(400, "不能把项目对象关联到自身")
    if not await project_item_exists(db, sid, body.source_type, body.source_id) or not await project_item_exists(db, sid, body.target_type, body.target_id):
        raise HTTPException(404, "要关联的项目对象不存在或不在当前空间")
    duplicate = await db.scalar(select(SharedLink).where(SharedLink.space_id == sid,
        SharedLink.source_type == body.source_type, SharedLink.source_id == body.source_id,
        SharedLink.target_type == body.target_type, SharedLink.target_id == body.target_id))
    if duplicate:
        return as_dict(duplicate, "id source_type source_id target_type target_id relation note created_by created_at")
    link = SharedLink(space_id=sid, source_type=body.source_type, source_id=body.source_id,
        target_type=body.target_type, target_id=body.target_id, relation=body.relation,
        note=body.note.strip(), created_by=uid)
    db.add(link)
    log(db, sid, actor.name, f"建立项目关联：{body.source_type} → {body.target_type}")
    await db.commit()
    return as_dict(link, "id source_type source_id target_type target_id relation note created_by created_at")


@router.delete("/{sid}/links/{link_id}")
async def delete_link(sid: str, link_id: str, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    await access(db, sid, uid, write=True)
    result = await db.execute(delete(SharedLink).where(SharedLink.id == link_id, SharedLink.space_id == sid))
    if result.rowcount != 1:
        raise HTTPException(404, "项目关联不存在")
    await db.commit()
    return {"ok": True}


@router.delete("/{sid}")
async def delete_space(sid: str, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    """负责人永久删除空间及其任务、讨论和成员关系。"""
    await access(db, sid, uid, manage=True)
    message_count = (await db.execute(delete(SharedMessage).where(SharedMessage.space_id == sid))).rowcount or 0
    asset_rows = (await db.scalars(select(SharedAsset).where(SharedAsset.space_id == sid))).all()
    asset_count = len(asset_rows)
    await db.execute(delete(SharedAsset).where(SharedAsset.space_id == sid))
    milestone_count = (await db.execute(delete(SharedMilestone).where(SharedMilestone.space_id == sid))).rowcount or 0
    await db.execute(delete(SharedDocumentVersion).where(SharedDocumentVersion.space_id == sid))
    await db.execute(delete(SharedSpreadsheetVersion).where(SharedSpreadsheetVersion.space_id == sid))
    await db.execute(delete(SharedLink).where(SharedLink.space_id == sid))
    document_count = (await db.execute(delete(SharedDocument).where(SharedDocument.space_id == sid))).rowcount or 0
    spreadsheet_count = (await db.execute(delete(SharedSpreadsheet).where(SharedSpreadsheet.space_id == sid))).rowcount or 0
    task_count = (await db.execute(delete(SharedTask).where(SharedTask.space_id == sid))).rowcount or 0
    member_count = (await db.execute(delete(SharedMember).where(SharedMember.space_id == sid))).rowcount or 0
    await db.execute(delete(SharedSpace).where(SharedSpace.id == sid))
    await db.commit()
    for asset in asset_rows:
        minio_service.delete_object(asset.object_key)
    return {"ok": True, "deleted": {"tasks": task_count, "documents": document_count, "spreadsheets": spreadsheet_count, "assets": asset_count, "milestones": milestone_count, "messages": message_count, "members": member_count}}


@router.post("/{sid}/invite")
async def invite(sid: str, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    space, member = await access(db, sid, uid, manage=True)
    space.invite_code = secrets.token_urlsafe(18)
    space.invite_expires_at = datetime.now(timezone.utc)+timedelta(days=7)
    log(db, sid, member.name, "更新了邀请码，旧码已失效")
    await db.commit()
    return {"code": space.invite_code, "expires_at": space.invite_expires_at}


@router.post("/{sid}/members")
async def direct_member(sid: str, body: DirectMemberBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    """按登录手机号直接加入空间；手机号对应稳定 owner_id，首次登录即可看到。"""
    _, actor = await access(db, sid, uid, manage=True)
    target_id = owner_id_for_phone(body.phone)
    if target_id == uid:
        raise HTTPException(400, "不能邀请当前登录账号，请填写另一位成员的手机号")
    member = await db.scalar(select(SharedMember).where(
        SharedMember.space_id == sid, SharedMember.owner_id == target_id))
    name = body.display_name.strip() or f"用户{body.phone[-4:]}"
    if member:
        member.name = name
        member.role = body.role
        result = "成员已在空间中，资料和权限已更新"
    else:
        member = SharedMember(space_id=sid, owner_id=target_id, name=name, role=body.role)
        db.add(member)
        result = "成员已加入空间"
    log(db, sid, actor.name, f"邀请了 {name}（{'只读成员' if body.role == 'viewer' else '协作成员'}）")
    await db.commit()
    return {**as_dict(member, "owner_id name role"), "message": result}


@router.patch("/{sid}/members/{member_id}")
async def member_role(sid: str, member_id: str, body: RoleBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    space, actor = await access(db, sid, uid, manage=True)
    member = await db.scalar(select(SharedMember).where(SharedMember.space_id == sid, SharedMember.owner_id == member_id))
    if not member or member_id == space.owner_id:
        raise HTTPException(400, "无法修改空间负责人的权限或成员不存在")
    member.role = body.role
    log(db, sid, actor.name, f"将 {member.name} 设为{'只读成员' if body.role == 'viewer' else '协作成员'}")
    await db.commit()
    return {"ok": True}


@router.delete("/{sid}/members/{member_id}")
async def remove_member(sid: str, member_id: str, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    space, actor = await access(db, sid, uid, manage=True)
    member = await db.scalar(select(SharedMember).where(SharedMember.space_id == sid, SharedMember.owner_id == member_id))
    if not member or member_id == space.owner_id:
        raise HTTPException(400, "无法移除空间负责人或成员不存在")
    await db.execute(update(SharedTask).where(SharedTask.space_id == sid, SharedTask.assignee_id == member_id)
        .values(assignee_id="", version=SharedTask.version+1))
    log(db, sid, actor.name, f"移除了 {member.name}，其任务已设为待分配")
    await db.delete(member)
    # Removed members cannot reuse a previously shared invite.
    space.invite_code = secrets.token_urlsafe(18)
    await db.commit()
    return {"ok": True}


@router.post("/{sid}/tasks")
async def create_task(sid: str, body: TaskBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    await assignee_check(db, sid, body.assignee_id)
    task = SharedTask(space_id=sid, **body.model_dump())
    db.add(task)
    await db.flush()
    log(db, sid, actor.name, f"创建任务：{task.title}", task.id)
    await db.commit()
    return {"id": task.id}


@router.patch("/{sid}/tasks/{tid}")
async def edit_task(sid: str, tid: str, body: UpdateTaskBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    await assignee_check(db, sid, body.assignee_id)
    task = await task_in_space(db, sid, tid)
    if body.status != task.status:
        raise HTTPException(400, "请使用“开始任务”“提交验收”或“验收处理”改变任务状态")
    result = await db.execute(update(SharedTask).where(SharedTask.id == tid, SharedTask.space_id == sid,
        SharedTask.version == body.version).values(**body.model_dump(exclude={"version"}), version=body.version+1))
    if result.rowcount != 1:
        raise HTTPException(409, "其他成员已修改此任务。请保留你的内容，重新打开最新任务后再保存。")
    status_label = {"todo": "待办", "doing": "进行中", "review": "待验收", "done": "已完成"}[body.status]
    log(db, sid, actor.name, f"更新任务：{body.title}（{status_label}）", tid)
    await db.commit()
    return {"ok": True}


@router.post("/{sid}/tasks/{tid}/start")
async def start_task(sid: str, tid: str, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    space, actor = await access(db, sid, uid, write=True)
    task = await task_in_space(db, sid, tid)
    if not task.assignee_id:
        raise HTTPException(400, "请先为任务指定负责人")
    if uid not in {task.assignee_id, space.owner_id}:
        raise HTTPException(403, "只有任务负责人可以开始执行")
    if task.status != "todo":
        raise HTTPException(400, "只有待办任务可以开始执行")
    await transition_task(db, task, "doing")
    log(db, sid, actor.name, f"开始执行任务：{task.title}", tid)
    await db.commit()
    return {"ok": True, "status": "doing"}


@router.post("/{sid}/tasks/{tid}/submit")
async def submit_task(sid: str, tid: str, body: SubmitBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    task = await task_in_space(db, sid, tid)
    if task.assignee_id != uid:
        raise HTTPException(403, "只有任务负责人可以提交验收")
    if task.status != "doing":
        raise HTTPException(400, "请先开始执行任务，再提交验收")
    await transition_task(db, task, "review")
    log(db, sid, actor.name, f"提交验收：{body.summary}", tid)
    await db.commit()
    return {"ok": True, "status": "review"}


@router.post("/{sid}/tasks/{tid}/review")
async def review_task(sid: str, tid: str, body: ReviewBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    space, actor = await access(db, sid, uid, manage=True)
    task = await task_in_space(db, sid, tid)
    if task.status != "review":
        raise HTTPException(400, "当前任务不在待验收状态")
    next_status = "done" if body.approved else "doing"
    await transition_task(db, task, next_status)
    note = body.comment.strip()
    action = "验收通过" if body.approved else "退回修改"
    log(db, sid, actor.name, f"{action}：{note or '未填写说明'}", tid)
    await db.commit()
    return {"ok": True, "status": next_status}


@router.post("/{sid}/documents")
async def create_document(sid: str, body: DocumentBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    document = SharedDocument(space_id=sid, title=body.title, content=body.content, created_by=uid)
    db.add(document)
    await db.flush()
    db.add(SharedDocumentVersion(space_id=sid, document_id=document.id, version=document.version,
        title=document.title, content=document.content, saved_by=uid))
    log(db, sid, actor.name, f"创建协作文档：《{document.title}》")
    await db.commit()
    return {"id": document.id, "version": document.version}


@router.post("/{sid}/spreadsheets")
async def create_spreadsheet(sid: str, body: SpreadsheetBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    sheet = SharedSpreadsheet(space_id=sid, title=body.title, data=body.data, created_by=uid)
    db.add(sheet)
    await db.flush()
    db.add(SharedSpreadsheetVersion(space_id=sid, spreadsheet_id=sheet.id, version=sheet.version,
        title=sheet.title, data=sheet.data, saved_by=uid))
    log(db, sid, actor.name, f"创建协作表格：《{sheet.title}》")
    await db.commit()
    return as_dict(sheet, "id title data version created_by created_at updated_at")


@router.patch("/{sid}/spreadsheets/{sheet_id}")
async def update_spreadsheet(sid: str, sheet_id: str, body: SpreadsheetBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    sheet = await spreadsheet_in_space(db, sid, sheet_id)
    sheet.title = body.title
    sheet.data = body.data
    sheet.version += 1
    sheet.updated_at = datetime.now(timezone.utc)
    db.add(SharedSpreadsheetVersion(space_id=sid, spreadsheet_id=sheet.id, version=sheet.version,
        title=sheet.title, data=sheet.data, saved_by=uid))
    log(db, sid, actor.name, f"更新协作表格：《{sheet.title}》")
    await db.commit()
    return {"ok": True, "version": sheet.version}


@router.post("/{sid}/assets/upload")
async def upload_asset(sid: str, file: UploadFile = File(...), uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    filename = sanitize_filename(file.filename or "未命名资料", max_len=180)
    data = await file.read(MAX_SHARED_ASSET_BYTES + 1)
    if not data:
        raise HTTPException(400, "不能上传空文件")
    if len(data) > MAX_SHARED_ASSET_BYTES:
        raise HTTPException(413, "单个共享资料不能超过 50MB")
    suffix = Path(filename).suffix.lower()
    object_key = f"collaboration/{sid}/{uuid4().hex}{suffix}"
    content_type = (file.content_type or "application/octet-stream")[:120]
    try:
        minio_service.upload_bytes(object_key=object_key, data=data, content_type=content_type)
    except Exception as exc:
        raise HTTPException(503, "资料上传失败，请确认对象存储服务正常后重试") from exc
    asset = SharedAsset(space_id=sid, filename=filename, object_key=object_key, content_type=content_type,
        size_bytes=len(data), uploader=actor.name)
    db.add(asset)
    log(db, sid, actor.name, f"上传了共享资料：{filename}")
    await db.commit()
    return as_dict(asset, "id filename content_type size_bytes uploader created_at")


@router.get("/{sid}/assets/{asset_id}/download")
async def download_asset(sid: str, asset_id: str, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    await access(db, sid, uid)
    asset = await db.scalar(select(SharedAsset).where(SharedAsset.space_id == sid, SharedAsset.id == asset_id))
    if not asset:
        raise HTTPException(404, "共享资料不存在")
    try:
        data = minio_service.download_bytes(asset.object_key)
    except Exception as exc:
        raise HTTPException(503, "资料暂时无法下载，请稍后重试") from exc
    return Response(content=data, media_type=asset.content_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(asset.filename)}"})


@router.post("/{sid}/milestones")
async def create_milestone(sid: str, body: MilestoneBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    milestone = SharedMilestone(space_id=sid, title=body.title, due_date=body.due_date, created_by=uid)
    db.add(milestone)
    log(db, sid, actor.name, f"新增里程碑：{milestone.title}")
    await db.commit()
    return as_dict(milestone, "id title due_date status created_by created_at")


@router.patch("/{sid}/milestones/{milestone_id}")
async def update_milestone(sid: str, milestone_id: str, body: MilestoneStatusBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    milestone = await db.scalar(select(SharedMilestone).where(
        SharedMilestone.space_id == sid, SharedMilestone.id == milestone_id))
    if not milestone:
        raise HTTPException(404, "里程碑不存在")
    milestone.status = body.status
    status_label = {"todo": "未开始", "doing": "进行中", "done": "已完成"}[body.status]
    log(db, sid, actor.name, f"更新里程碑“{milestone.title}”为{status_label}")
    await db.commit()
    return {"ok": True}


@router.patch("/{sid}/documents/{did}")
async def update_document(sid: str, did: str, body: UpdateDocumentBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    document = await document_in_space(db, sid, did)
    result = await db.execute(update(SharedDocument).where(
        SharedDocument.id == did, SharedDocument.version == body.version).values(
        title=body.title, content=body.content, version=body.version + 1, updated_at=datetime.now(timezone.utc)))
    if result.rowcount != 1:
        raise HTTPException(409, "文档已被其他成员更新。请刷新后合并你的内容再保存。")
    db.add(SharedDocumentVersion(space_id=sid, document_id=did, version=body.version + 1,
        title=body.title, content=body.content, saved_by=uid))
    log(db, sid, actor.name, f"更新协作文档：《{document.title}》")
    await db.commit()
    return {"ok": True, "version": body.version + 1}


@router.get("/{sid}/documents/{did}/versions")
async def document_versions(sid: str, did: str, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    """Return immutable checkpoints without loading every large document body."""
    await access(db, sid, uid)
    await document_in_space(db, sid, did)
    rows = (await db.scalars(select(SharedDocumentVersion).where(
        SharedDocumentVersion.space_id == sid, SharedDocumentVersion.document_id == did).order_by(
        SharedDocumentVersion.version.desc()).limit(100))).all()
    return [as_dict(row, "version title saved_by created_at") for row in rows]


@router.post("/{sid}/documents/{did}/versions/restore")
async def restore_document_version(sid: str, did: str, body: RestoreVersionBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    document = await document_in_space(db, sid, did)
    source = await db.scalar(select(SharedDocumentVersion).where(
        SharedDocumentVersion.space_id == sid, SharedDocumentVersion.document_id == did,
        SharedDocumentVersion.version == body.version))
    if not source:
        raise HTTPException(404, "未找到该文档版本")
    document.title, document.content = source.title, source.content
    document.version += 1
    document.updated_at = datetime.now(timezone.utc)
    db.add(SharedDocumentVersion(space_id=sid, document_id=did, version=document.version,
        title=document.title, content=document.content, saved_by=uid))
    log(db, sid, actor.name, f"将协作文档《{document.title}》恢复至版本 {body.version}")
    await db.commit()
    return {"ok": True, "version": document.version, "title": document.title, "content": document.content}


@router.get("/{sid}/spreadsheets/{sheet_id}/versions")
async def spreadsheet_versions(sid: str, sheet_id: str, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    await access(db, sid, uid)
    await spreadsheet_in_space(db, sid, sheet_id)
    rows = (await db.scalars(select(SharedSpreadsheetVersion).where(
        SharedSpreadsheetVersion.space_id == sid, SharedSpreadsheetVersion.spreadsheet_id == sheet_id).order_by(
        SharedSpreadsheetVersion.version.desc()).limit(100))).all()
    return [as_dict(row, "version title saved_by created_at") for row in rows]


@router.post("/{sid}/spreadsheets/{sheet_id}/versions/restore")
async def restore_spreadsheet_version(sid: str, sheet_id: str, body: RestoreVersionBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    sheet = await spreadsheet_in_space(db, sid, sheet_id)
    source = await db.scalar(select(SharedSpreadsheetVersion).where(
        SharedSpreadsheetVersion.space_id == sid, SharedSpreadsheetVersion.spreadsheet_id == sheet_id,
        SharedSpreadsheetVersion.version == body.version))
    if not source:
        raise HTTPException(404, "未找到该表格版本")
    sheet.title, sheet.data = source.title, source.data
    sheet.version += 1
    sheet.updated_at = datetime.now(timezone.utc)
    db.add(SharedSpreadsheetVersion(space_id=sid, spreadsheet_id=sheet_id, version=sheet.version,
        title=sheet.title, data=sheet.data, saved_by=uid))
    log(db, sid, actor.name, f"将协作表格《{sheet.title}》恢复至版本 {body.version}")
    await db.commit()
    return {"ok": True, "version": sheet.version, "title": sheet.title, "data": sheet.data}


@router.post("/{sid}/messages")
async def message(sid: str, body: MessageBody, uid: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    _, actor = await access(db, sid, uid, write=True)
    if body.task_id and not await db.scalar(select(SharedTask.id).where(SharedTask.space_id == sid, SharedTask.id == body.task_id)):
        raise HTTPException(404, "任务不存在")
    if body.document_id and not await db.scalar(select(SharedDocument.id).where(
        SharedDocument.space_id == sid, SharedDocument.id == body.document_id)):
        raise HTTPException(404, "协作文档不存在")
    if body.task_id and body.document_id:
        raise HTTPException(400, "留言只能关联一个任务或协作文档")
    if not body.content.strip():
        raise HTTPException(400, "留言不能为空")
    message_kind = "document_comment" if body.document_id else "comment"
    entry = SharedMessage(space_id=sid, author=actor.name, content=body.content.strip(), task_id=body.task_id,
        document_id=body.document_id, kind=message_kind)
    db.add(entry)
    await db.commit()
    return {"ok": True}
