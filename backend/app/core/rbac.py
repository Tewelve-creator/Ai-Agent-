"""体验模式 RBAC：角色与权限点定义（登录自选角色，可按菜单/接口裁剪）。"""

from __future__ import annotations

ROLE_EMPLOYEE = "employee"
ROLE_DEPT_MANAGER = "dept_manager"
ROLE_HR = "hr"
ROLE_FINANCE = "finance"
ROLE_ADMIN = "admin"

# 会议相关权限全集（再按角色裁剪）
MEETING_PERM_KEYS = (
    "meeting:create",
    "meeting:host",
    "meeting:join",
    "meeting:share",
    "calendar:write",
)

ROLE_DEFS: dict[str, dict] = {
    ROLE_EMPLOYEE: {
        "code": ROLE_EMPLOYEE,
        "label": "员工",
        "desc": "日常办公：邮件、日程、发起审批、参加会议",
        "permissions": [
            "home:view",
            "agent:assistant",
            "agent:attendance",
            # 小程序「待审 / 观测」与交办关联流程共用工作流只读/审核能力
            "agent:workflow",
            "agent:rag",
            "attendance:self",
            "email:use",
            "calendar:write",
            "meeting:create",
            "meeting:join",
            "meeting:share",
            "oa:create",
            "oa:view",
        ],
    },
    ROLE_DEPT_MANAGER: {
        "code": ROLE_DEPT_MANAGER,
        "label": "部门经理",
        "desc": "本部门审批与团队日程协同",
        "permissions": [
            "home:view",
            "agent:assistant",
            "agent:attendance",
            "agent:workflow",
            "agent:multi",
            "agent:rag",
            "attendance:self",
            "attendance:team",
            "email:use",
            "calendar:write",
            "meeting:create",
            "meeting:host",
            "meeting:join",
            "meeting:share",
            "oa:create",
            "oa:view",
            "oa:approve",
            "oa:approve:dept",
        ],
    },
    ROLE_HR: {
        "code": ROLE_HR,
        "label": "HR",
        "desc": "请假、出差等人事类审批",
        "permissions": [
            "home:view",
            "agent:assistant",
            "agent:attendance",
            "agent:rag",
            "attendance:self",
            "attendance:team",
            "attendance:review",
            "email:use",
            "calendar:write",
            "meeting:create",
            "meeting:join",
            "meeting:share",
            "oa:create",
            "oa:view",
            "oa:approve",
            "oa:approve:hr",
            "oa:approve:leave",
        ],
    },
    ROLE_FINANCE: {
        "code": ROLE_FINANCE,
        "label": "财务",
        "desc": "报销、采购等金额类审批",
        "permissions": [
            "home:view",
            "agent:assistant",
            "agent:attendance",
            "agent:excel",
            "agent:data",
            "attendance:self",
            "email:use",
            "calendar:write",
            "meeting:create",
            "meeting:join",
            "meeting:share",
            "oa:create",
            "oa:view",
            "oa:approve",
            "oa:approve:finance",
            "oa:approve:reimburse",
        ],
    },
    ROLE_ADMIN: {
        "code": ROLE_ADMIN,
        "label": "管理员",
        "desc": "系统配置、用户与角色管理（体验模式可自选）",
        "permissions": [
            "home:view",
            "agent:assistant",
            "agent:attendance",
            "agent:rag",
            "agent:workflow",
            "agent:multi",
            "agent:excel",
            "agent:ppt",
            "agent:data",
            "agent:browser",
            "agent:integration",
            "attendance:self",
            "attendance:team",
            "attendance:review",
            "attendance:admin",
            "system:viz",
            "system:settings",
            "email:use",
            "calendar:write",
            "meeting:create",
            "meeting:host",
            "meeting:join",
            "meeting:share",
            "oa:create",
            "oa:view",
            "oa:approve",
            "oa:approve:dept",
            "oa:approve:hr",
            "oa:approve:leave",
            "oa:approve:finance",
            "oa:approve:reimburse",
            "admin:users",
            "admin:roles",
            "*",
        ],
    },
}


def normalize_role(role: str | None) -> str:
    code = (role or "").strip().lower()
    if code in ROLE_DEFS:
        return code
    return ROLE_EMPLOYEE


def role_label(role: str | None) -> str:
    return str(ROLE_DEFS[normalize_role(role)]["label"])


def permissions_for_role(role: str | None) -> list[str]:
    return list(ROLE_DEFS[normalize_role(role)]["permissions"])


def has_permission(role: str | None, perm: str) -> bool:
    perms = set(permissions_for_role(role))
    if "*" in perms:
        return True
    return perm in perms


def meeting_permissions_for_role(role: str | None) -> list[str]:
    """返回当前角色在会议场景下可用的权限点。"""
    if has_permission(role, "*"):
        return list(MEETING_PERM_KEYS)
    return [p for p in MEETING_PERM_KEYS if has_permission(role, p)]


# —— OA：流程类型 → 审批链 / 当前节点可批角色 ——

HR_FLOW_TYPES = frozenset({"leave", "trip", "seal"})
FINANCE_FLOW_TYPES = frozenset({"reimburse", "purchase"})
ADMIN_FLOW_TYPES = frozenset({"contract"})


def nodes_for_flow_type(flow_type: str, *, draft: bool = False) -> list[dict]:
    """按单据类型生成审批节点。"""
    ft = (flow_type or "").strip().lower()
    if ft in HR_FLOW_TYPES:
        names = ["申请人发起", "部门经理审批", "HR审批", "结束"]
    elif ft in FINANCE_FLOW_TYPES:
        names = ["申请人发起", "部门经理审批", "财务审批", "结束"]
    elif ft in ADMIN_FLOW_TYPES:
        names = ["申请人发起", "部门经理审批", "总经理审批", "结束"]
    else:
        names = ["申请人发起", "部门经理审批", "结束"]

    if draft:
        return [
            {"name": n, "status": "current" if i == 0 else "wait"}
            for i, n in enumerate(names)
        ]
    return [
        {
            "name": n,
            "status": "done" if i == 0 else ("current" if i == 1 else "wait"),
        }
        for i, n in enumerate(names)
    ]


def role_can_approve_flow(
    role: str | None,
    *,
    flow_type: str,
    current_node: str,
    status: str,
) -> bool:
    """当前角色是否可对本单执行同意/驳回/转交。"""
    if (status or "").strip().lower() != "pending":
        return False
    code = normalize_role(role)
    if has_permission(code, "*"):
        return True
    if not has_permission(code, "oa:approve"):
        return False

    node = (current_node or "").strip()
    ft = (flow_type or "").strip().lower()

    if node.startswith("转交"):
        return True
    if node == "部门经理审批":
        return has_permission(code, "oa:approve:dept")
    if node == "HR审批":
        return has_permission(code, "oa:approve:hr") and ft in HR_FLOW_TYPES
    if node == "财务审批":
        return has_permission(code, "oa:approve:finance") and ft in FINANCE_FLOW_TYPES
    if node == "总经理审批":
        return code == ROLE_ADMIN
    return False


def default_home_path(role: str | None) -> str:
    """体验模式：不同身份登录后默认入口。"""
    code = normalize_role(role)
    if code == ROLE_EMPLOYEE:
        return "/calendar"
    if code in (ROLE_DEPT_MANAGER, ROLE_HR, ROLE_FINANCE, ROLE_ADMIN):
        return "/oa"
    return "/home"
