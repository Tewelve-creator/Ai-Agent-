"""注册全部业务模型，供 Base.metadata.create_all 建表。"""

from app.models.assistant import (
    Conversation,
    ConversationShare,
    GeneratedArtifact,
    Message,
    Task,
    UploadedFile,
)
from app.models.attendance import (
    AttendanceAuditLog,
    AttendanceAppeal,
    AttendanceDaily,
    AttendanceEvent,
    AttendanceMakeupRequest,
    AttendanceRecord,
    AttendanceSettings,
    AttendanceShift,
    AttendanceSite,
    AttendanceUserShiftDefault,
    BiometricProfile,
)
from app.models.browser import BrowserRun
from app.models.collaboration import SharedSpace, SharedMember, SharedTask, SharedDocument, SharedSpreadsheet, SharedDocumentVersion, SharedSpreadsheetVersion, SharedAsset, SharedMilestone, SharedMessage, SharedLink
from app.models.calendar import CalendarEvent, CalendarVideoSession
from app.models.common import FileObject, TaskRecord
from app.models.email import Email
from app.models.oa import OAFlow
from app.models.notification import AppNotification
from app.models.org import OrgDepartment, OrgDepartmentMember
from app.models.ppt import PptJob
from app.models.rag import Chunk, Document, KnowledgeBase
from app.models.rag_log import RagQueryLog
from app.models.workflow import AgentRun, TaskDispatch, Workflow, WorkflowRun

__all__ = [
    "Conversation",
    "ConversationShare",
    "GeneratedArtifact",
    "Message",
    "Task",
    "UploadedFile",
    "AttendanceSite",
    "AttendanceSettings",
    "AttendanceShift",
    "AttendanceUserShiftDefault",
    "AttendanceDaily",
    "BiometricProfile",
    "AttendanceRecord",
    "AttendanceEvent",
    "AttendanceAuditLog",
    "AttendanceMakeupRequest",
    "AttendanceAppeal",
    "Email",
    "CalendarEvent",
    "CalendarVideoSession",
    "OAFlow",
    "AppNotification",
    "OrgDepartment",
    "OrgDepartmentMember",
    "FileObject",
    "TaskRecord",
    "KnowledgeBase",
    "Document",
    "Chunk",
    "RagQueryLog",
    "BrowserRun",
    "Workflow",
    "WorkflowRun",
    "AgentRun",
    "TaskDispatch",
    "PptJob",
    "SharedSpace",
    "SharedMember",
    "SharedTask",
    "SharedDocument",
    "SharedSpreadsheet",
    "SharedDocumentVersion",
    "SharedSpreadsheetVersion",
    "SharedAsset",
    "SharedMilestone",
    "SharedMessage",
    "SharedLink",
]
