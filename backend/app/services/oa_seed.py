from datetime import datetime, timezone

from app.schemas.oa import OAFlowCreate

DEFAULT_NODES = [
    {"name": "申请人发起", "status": "done"},
    {"name": "部门经理审批", "status": "current"},
    {"name": "HR审批", "status": "pending"},
    {"name": "总经理审批", "status": "pending"},
    {"name": "结束", "status": "pending"},
]

SEED_FLOWS: list[OAFlowCreate] = [
    OAFlowCreate(
        title="请假申请",
        flow_type="leave",
        applicant="张三",
        department="产品研发部",
        content="年假申请 3 天",
        detail={
            "leave_type": "年假",
            "start_date": "2025-05-28",
            "end_date": "2025-05-30",
            "days": 3,
            "reason": "家庭事务处理",
            "emergency_contact": "13800001111",
        },
        attachments=[
            {"name": "请假申请表.pdf", "size": "256 KB"},
            {"name": "行程安排.xlsx", "size": "88 KB"},
        ],
        scope="todo",
        status="pending",
    ),
    OAFlowCreate(
        title="报销申请",
        flow_type="reimburse",
        applicant="李四",
        department="市场部",
        content="差旅报销 3280 元",
        detail={"amount": 3280, "category": "差旅"},
        attachments=[{"name": "发票汇总.pdf", "size": "412 KB"}],
        scope="todo",
        status="pending",
    ),
    OAFlowCreate(
        title="出差申请",
        flow_type="trip",
        applicant="王五",
        department="销售部",
        content="前往上海拜访客户",
        detail={"city": "上海", "days": 2},
        scope="todo",
        status="pending",
    ),
    OAFlowCreate(
        title="采购申请",
        flow_type="purchase",
        applicant="赵六",
        department="行政部",
        content="办公设备采购",
        detail={"budget": 12000},
        scope="todo",
        status="pending",
    ),
    OAFlowCreate(
        title="合同审批",
        flow_type="contract",
        applicant="管理员",
        department="产品研发部",
        content="TechCorp 合作合同",
        detail={"partner": "TechCorp"},
        scope="mine",
        status="pending",
    ),
    OAFlowCreate(
        title="用印申请",
        flow_type="seal",
        applicant="管理员",
        department="产品研发部",
        content="合同盖章",
        detail={"seal_type": "公章"},
        scope="done",
        status="approved",
    ),
]

# attach submitted_at and nodes at service layer
SEED_META = {
    "请假申请": {"flow_no": "QJ-20250524-0012", "submitted_at": datetime(2025, 5, 24, 9, 12, tzinfo=timezone.utc)},
    "报销申请": {"flow_no": "BX-20250523-0008", "submitted_at": datetime(2025, 5, 23, 14, 30, tzinfo=timezone.utc)},
    "出差申请": {"flow_no": "CC-20250522-0005", "submitted_at": datetime(2025, 5, 22, 11, 5, tzinfo=timezone.utc)},
    "采购申请": {"flow_no": "CG-20250521-0003", "submitted_at": datetime(2025, 5, 21, 16, 40, tzinfo=timezone.utc)},
    "合同审批": {"flow_no": "HT-20250520-0011", "submitted_at": datetime(2025, 5, 20, 10, 18, tzinfo=timezone.utc)},
    "用印申请": {"flow_no": "YY-20250518-0002", "submitted_at": datetime(2025, 5, 18, 9, 0, tzinfo=timezone.utc)},
}
