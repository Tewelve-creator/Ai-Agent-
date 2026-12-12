from fastapi import APIRouter

from app.api.v1.endpoints import (
    agents,
    assistant,
    attendance,
    auth,
    browser,
    calendar,
    collaboration,
    data,
    email,
    excel,
    health,
    home,
    integration,
    meeting_invites,
    memory,
    notifications,
    oa,
    org,
    ppt,
    rag,
    realtime,
    settings as settings_ep,
    task_dispatch,
    tasks,
    viz,
    workflow,
)

api_router = APIRouter()
api_router.include_router(collaboration.router, prefix="/collaboration", tags=["Collaboration"])
api_router.include_router(collaboration.realtime_router, prefix="/collaboration", tags=["Collaboration realtime"])
api_router.include_router(health.router, tags=["Health"])
api_router.include_router(home.router, prefix="/home", tags=["Home"])
api_router.include_router(memory.router, prefix="/memory", tags=["Enterprise Memory"])
api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(attendance.router, prefix="/attendance", tags=["Attendance"])
api_router.include_router(org.router, prefix="/org", tags=["Org"])
api_router.include_router(assistant.router, prefix="/assistant", tags=["Assistant"])
api_router.include_router(email.router, prefix="/email", tags=["Email Agent"])
api_router.include_router(calendar.router, prefix="/calendar", tags=["Calendar"])
api_router.include_router(oa.router, prefix="/oa", tags=["OA"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["Notifications"])
api_router.include_router(realtime.router, prefix="/realtime", tags=["Realtime"])
api_router.include_router(rag.router, prefix="/rag", tags=["RAG"])
api_router.include_router(browser.router, prefix="/browser", tags=["Browser Agent"])
api_router.include_router(workflow.router, prefix="/workflow", tags=["Workflow"])
api_router.include_router(task_dispatch.router, prefix="/dispatch", tags=["Task Dispatch"])
api_router.include_router(meeting_invites.router, prefix="/meeting-invites", tags=["Meeting Invites"])
api_router.include_router(agents.router, prefix="/agents", tags=["Multi Agent"])
api_router.include_router(excel.router, prefix="/excel", tags=["Excel Agent"])
api_router.include_router(data.router, prefix="/data", tags=["Data Analysis"])
api_router.include_router(ppt.router, prefix="/ppt", tags=["PPT Agent"])
api_router.include_router(tasks.router, tags=["Assistant Tasks"])
api_router.include_router(integration.router, prefix="/integration", tags=["Integration"])
api_router.include_router(settings_ep.router, prefix="/settings", tags=["Settings"])
api_router.include_router(viz.router, prefix="/viz", tags=["Visualization"])
