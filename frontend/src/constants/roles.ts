/** 体验模式 RBAC：与后端 app.core.rbac 对齐 */

export type RoleCode = "employee" | "dept_manager" | "hr" | "finance" | "admin";

export type RoleDef = {
  code: RoleCode;
  label: string;
  desc: string;
};

export const ROLE_OPTIONS: RoleDef[] = [
  {
    code: "employee",
    label: "员工",
    desc: "日常办公：邮件、日程、发起审批、参加会议"
  },
  {
    code: "dept_manager",
    label: "部门经理",
    desc: "本部门审批与团队日程协同"
  },
  {
    code: "hr",
    label: "HR",
    desc: "请假、出差等人事类审批"
  },
  {
    code: "finance",
    label: "财务",
    desc: "报销、采购等金额类审批"
  },
  {
    code: "admin",
    label: "管理员",
    desc: "系统配置、用户与角色管理"
  }
];

/** 员工兜底权限（本地无 permissions 时） */
const EMPLOYEE_FALLBACK = [
  "home:view",
  "agent:assistant",
  "agent:attendance",
  "attendance:self",
  "email:use",
  "calendar:write",
  "meeting:create",
  "meeting:join",
  "meeting:share",
  "oa:create",
  "oa:view"
];

/** 路由 / 菜单 → 所需权限（任一满足即可进入） */
export const ROUTE_PERMISSIONS: Record<string, string[]> = {
  "/home": ["home:view", "*"],
  "/tutorial": ["home:view", "*"],
  "/memory": ["home:view", "*"],
  "/collaboration": ["home:view", "*"],
  "/assistant": ["agent:assistant", "*"],
  "/attendance": ["attendance:self", "*"],
  "/email": ["email:use", "*"],
  "/calendar": ["calendar:write", "*"],
  "/oa": ["oa:view", "*"],
  "/rag": ["agent:rag", "*"],
  "/workflow": ["agent:workflow", "*"],
  "/dispatch": ["agent:workflow", "*"],
  "/multi-agent": ["agent:multi", "*"],
  "/excel": ["agent:excel", "*"],
  "/ppt": ["agent:ppt", "*"],
  "/data": ["agent:data", "*"],
  "/browser-agent": ["agent:browser", "*"],
  "/integration": ["agent:integration", "*"],
  "/viz": ["system:viz", "*"],
  "/settings": ["system:settings", "*"],
  "/operations": ["system:settings", "*"],
  "/profile": ["home:view", "agent:assistant", "attendance:self", "*"],
  "/m/dispatch": ["agent:workflow", "*"],
  "/m/adjudicate": ["agent:multi", "*"],
  "/m/observe": ["agent:workflow", "agent:multi", "*"],
  "/m/review": ["agent:workflow", "*"]
};

export function roleLabel(code?: string | null) {
  return ROLE_OPTIONS.find((r) => r.code === code)?.label || "员工";
}

export function hasPermission(permissions: string[] | undefined, key: string) {
  if (permissions?.includes("*")) return true;
  if (!permissions || permissions.length === 0) {
    return EMPLOYEE_FALLBACK.includes(key);
  }
  return permissions.includes(key);
}

export function canAccessPath(permissions: string[] | undefined, path: string) {
  const segments = (path || "").split("?")[0].split("/").filter(Boolean);
  const keyed = segments[0] === "m" ? `/m/${segments[1] || ""}` : `/${segments[0] || ""}`;
  if (keyed === "/" || keyed === "/home" || keyed === "/assistant") return true;
  const need = ROUTE_PERMISSIONS[keyed];
  if (!need) return true;
  return need.some((p) => hasPermission(permissions, p));
}

/** 登录后默认入口（体验模式按身份分流） */
export function defaultHomeForRole(role?: string | null): string {
  const code = (role || "employee").toLowerCase();
  if (code === "employee") return "/calendar";
  if (code === "dept_manager" || code === "hr" || code === "finance" || code === "admin") {
    return "/oa";
  }
  return "/home";
}

export function defaultOAScope(role?: string | null): "todo" | "mine" {
  const code = (role || "employee").toLowerCase();
  if (code === "employee") return "mine";
  return "todo";
}

/** 前端粗判：当前节点是否可由本角色处理（与后端规则对齐） */
export function canApproveOAFlow(
  role: string | undefined,
  permissions: string[] | undefined,
  flow: { flow_type?: string; current_node?: string; status?: string }
): boolean {
  if ((flow.status || "").toLowerCase() !== "pending") return false;
  if (hasPermission(permissions, "*")) return true;
  if (!hasPermission(permissions, "oa:approve")) return false;

  const node = (flow.current_node || "").trim();
  const ft = (flow.flow_type || "").toLowerCase();
  if (node.startsWith("转交")) return true;
  if (node === "部门经理审批") return hasPermission(permissions, "oa:approve:dept");
  if (node === "HR审批") {
    return hasPermission(permissions, "oa:approve:hr") && ["leave", "trip", "seal"].includes(ft);
  }
  if (node === "财务审批") {
    return (
      hasPermission(permissions, "oa:approve:finance") &&
      ["reimburse", "purchase"].includes(ft)
    );
  }
  if (node === "总经理审批") return (role || "").toLowerCase() === "admin";
  return false;
}
