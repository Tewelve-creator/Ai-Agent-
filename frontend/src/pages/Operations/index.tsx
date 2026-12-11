import {
  AuditOutlined, BellOutlined, DatabaseOutlined, DeploymentUnitOutlined,
  FileDoneOutlined, FileExcelOutlined, FundOutlined, InboxOutlined, SafetyCertificateOutlined, ThunderboltOutlined,
} from "@ant-design/icons";
import { Alert, Button, Card, Checkbox, Input, List, Modal, Select, Statistic, Tag, Upload, message } from "antd";
import type { UploadFile } from "antd";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../services/api";
import { downloadWithAuth } from "../../utils/ownerId";

type Health = { status: string; ready: boolean; checks: Record<string, string>; error_type?: string };
type Todo = { id: string; source: string; kind?: string; title: string; path: string; priority?: string; actionable?: boolean };

const MODULES = [
  ["统一待办中心", "集中处理审批、任务交办、人工审核与邮件待办。", "/home", FileDoneOutlined],
  ["任务 SLA 与提醒", "跟踪截止时间、超时项与需要催办的任务。", "/dispatch", BellOutlined],
  ["工作流模板", "复用邮件分拣、合同审核、周报等流程模板。", "/workflow", DeploymentUnitOutlined],
  ["审批规则", "管理审批流、处理节点和角色可见范围。", "/oa", SafetyCertificateOutlined],
  ["Agent 执行治理", "查看协同任务、执行过程与人工审核节点。", "/multi-agent", ThunderboltOutlined],
  ["知识库运营", "维护企业资料、查询质量和内容来源。", "/rag", DatabaseOutlined],
  ["权限与审计", "管理用户、角色、授权范围及系统设置。", "/settings", AuditOutlined],
  ["经营驾驶舱", "查看任务、自动化和运营指标趋势。", "/viz", FundOutlined],
] as const;

const optionalLabel: Record<string, string> = { configured: "已配置", not_configured: "未配置" };

function classifyUnreadEmail(item: any) {
  const text = `${item.subject || ""} ${item.category || ""} ${item.snippet || ""}`;
  if (/(工作交办|任务交办|请处理任务)/.test(text)) return "交办提醒";
  if (/(通知任务|任务通知|任务已分配)/.test(text)) return "任务通知";
  if (/(待办|待处理|待跟进|请处理)/.test(text)) return "待办提醒";
  return "未读邮件";
}

const sourceTagColor: Record<string, string> = {
  "任务交办": "blue", "OA 审批": "orange", "工作流审核": "purple",
  "邮件": "cyan", "考勤异常": "red",
};

export default function OperationsPage() {
  const navigate = useNavigate();
  const [health, setHealth] = useState<Health | null>(null);
  const [loading, setLoading] = useState(true);
  const [todos, setTodos] = useState<Todo[]>([]);
  const [todoLoading, setTodoLoading] = useState(true);
  const [source, setSource] = useState("全部");
  const [keyword, setKeyword] = useState("");
  const [restoreOpen, setRestoreOpen] = useState(false);
  const [restoreFile, setRestoreFile] = useState<UploadFile | null>(null);
  const [restoreConfirmed, setRestoreConfirmed] = useState(false);
  const [restoring, setRestoring] = useState(false);

  const loadHealth = useCallback(async () => {
    setLoading(true);
    try {
      const response = await fetch("/api/v1/health");
      const body = await response.json();
      if (!response.ok || !body?.data) throw new Error("health check failed");
      setHealth(body.data);
    } catch {
      setHealth({ status: "unavailable", ready: false, checks: { application: "unavailable", database: "unavailable" } });
    } finally { setLoading(false); }
  }, []);

  const loadTodos = useCallback(async () => {
    setTodoLoading(true);
    const results = await Promise.allSettled([
      api.get("/dispatch/", { params: { box: "active", limit: 20 } }),
      api.get("/oa", { params: { scope: "todo", page: 1, page_size: 20 } }),
      api.get("/workflow/pending-reviews", { params: { limit: 20 } }),
      api.get("/email", { params: { folder: "inbox", status: "unread", page: 1, page_size: 20 } }),
      api.get("/attendance/makeup", { params: { scope: "team", status: "pending" } }),
      api.get("/attendance/appeals", { params: { scope: "team", status: "pending" } }),
    ]);
    const getItems = (index: number) => results[index].status === "fulfilled" ? (((results[index] as PromiseFulfilledResult<any>).value.data?.data?.items || (results[index] as PromiseFulfilledResult<any>).value.data?.data || [])) : [];
    setTodos([
      ...getItems(0).map((item: any) => ({ id: `dispatch-${item.id}`, source: "任务交办", title: item.title || "待处理任务", path: "/dispatch", priority: item.priority, actionable: true })),
      ...getItems(1).map((item: any) => ({ id: `oa-${item.id}`, source: "OA 审批", title: item.title || item.subject || "待审批申请", path: "/oa" })),
      ...getItems(2).map((item: any) => ({ id: `workflow-${item.task_id || item.id}`, source: "工作流审核", title: item.name || item.workflow_name || "待人工审核工作流", path: "/workflow" })),
      ...getItems(3).map((item: any) => ({
        id: `email-${item.id}`,
        source: "邮件",
        kind: classifyUnreadEmail(item),
        title: item.subject || "无主题未读邮件",
        path: "/email",
      })),
      ...getItems(4).map((item: any) => ({ id: `makeup-${item.id}`, source: "考勤异常", title: `补卡申请：${item.owner_name || item.owner_id || "员工"}`, path: "/attendance" })),
      ...getItems(5).map((item: any) => ({ id: `appeal-${item.id}`, source: "考勤异常", title: `异常申诉：${item.owner_name || item.owner_id || "员工"}`, path: "/attendance" })),
    ]);
    setTodoLoading(false);
  }, []);

  useEffect(() => { void loadHealth(); void loadTodos(); }, [loadHealth, loadTodos]);
  const ok = health?.ready === true;
  const applicationReady = health?.checks.application === "ready";
  const databaseReady = health?.checks.database === "ready";
  const databaseEngine = health?.checks.database_engine || "";
  const isSqlite = databaseEngine === "sqlite";
  const isPostgres = databaseEngine === "postgresql";
  const healthValue = (ready: boolean) => loading ? "检查中" : ready ? "正常" : "异常";
  const healthColor = (ready: boolean) => loading ? "#64748b" : ready ? "#16a34a" : "#dc2626";
  const migrationLabel = health?.checks.schema_migration === "not_initialized" ? "本地模式（无需迁移）" : String(health?.checks.schema_migration || "检查中").replace("tracked:", "已记录版本 ");
  const filteredTodos = useMemo(() => todos.filter((todo) => (source === "全部" || todo.source === source) && todo.title.toLowerCase().includes(keyword.trim().toLowerCase())), [todos, source, keyword]);

  const urge = async (todo: Todo) => {
    try {
      await api.post(`/dispatch/${todo.id.replace("dispatch-", "")}/message`, { text: "请关注该任务的截止时间，并更新处理进展。", kind: "urge", actor_label: "运营中心" });
      message.success("已发送催办提醒");
    } catch (error: any) { message.error(error?.message || "催办发送失败，请稍后重试"); }
  };
  const downloadBackup = async () => {
    try {
      await downloadWithAuth("/api/v1/health/backup", isPostgres ? "aioffice-postgresql-backup.dump" : "aioffice-local-backup.db");
      message.success(isPostgres ? "PostgreSQL 备份已开始下载" : "SQLite 本地备份已开始下载");
    } catch (error: any) {
      message.error(error?.message || "备份下载失败，请确认数据库服务后重试");
    }
  };
  const downloadReadableExport = async () => {
    try {
      await downloadWithAuth("/api/v1/health/export/readable", "aioffice-readable-data.xlsx");
      message.success("Excel 业务数据已开始下载");
    } catch (error: any) {
      message.error(error?.message || "Excel 导出失败，请稍后重试");
    }
  };
  const restoreBackup = async () => {
    if (!restoreFile?.originFileObj || !restoreConfirmed) return;
    setRestoring(true);
    try {
      const form = new FormData(); form.append("file", restoreFile.originFileObj);
      await api.post("/health/backup/restore?confirm=true", form, { headers: { "Content-Type": "multipart/form-data" } });
      message.success("本地备份已恢复，系统已保留恢复前快照");
      setRestoreOpen(false); setRestoreFile(null); setRestoreConfirmed(false); void loadHealth(); void loadTodos();
    } catch (error: any) { message.error(error?.response?.data?.detail || error?.message || "恢复失败"); }
    finally { setRestoring(false); }
  };

  return <div className="max-w-6xl mx-auto pb-10">
    <section className="rounded-3xl bg-gradient-to-br from-[#0b1e45] via-[#163f91] to-[#0a7a8c] p-7 md:p-10 text-white shadow-xl">
      <Tag color={loading ? "processing" : ok ? "success" : "error"} className="!m-0 !border-0">{loading ? "正在检查服务" : ok ? "系统运行正常" : "需要处理"}</Tag>
      <div className="mt-5 flex flex-wrap items-end justify-between gap-5"><div><h1 className="m-0 text-3xl md:text-4xl">运营与治理中心</h1><p className="mb-0 mt-3 max-w-2xl text-blue-100">系统状态、备份恢复和跨模块待办，都在这里集中处理。</p></div><Button onClick={() => void loadHealth()} loading={loading}>重新检查</Button></div>
    </section>
    <div className="mt-6 grid gap-4 md:grid-cols-3">
      <Card><Statistic title="应用服务" value={healthValue(applicationReady)} valueStyle={{ color: healthColor(applicationReady) }} /></Card>
      <Card><Statistic title="数据库" value={healthValue(databaseReady)} valueStyle={{ color: healthColor(databaseReady) }} /></Card>
      <Card><Statistic title="待处理事项" value={todoLoading ? "加载中" : todos.length} suffix={todoLoading ? "" : "项"} /></Card>
    </div>
    {!loading && !ok && <Alert className="mt-5" type="error" showIcon message="服务依赖不可用" description={`请检查数据库连接后重试。${health?.error_type ? ` 错误类型：${health.error_type}` : ""}`} />}
    <Card className="mt-6" title="依赖状态" extra={<span className="text-xs text-slate-400">未配置的可选服务不影响本地办公功能</span>}><div className="grid gap-3 sm:grid-cols-3">{[["Redis", health?.checks.redis], ["对象存储", health?.checks.object_storage], ["模型服务", health?.checks.model_service]].map(([name, status]) => <div key={name} className="flex items-center justify-between rounded-xl bg-slate-50 px-4 py-3"><span>{name}</span><Tag color={status === "configured" ? "success" : "default"}>{optionalLabel[String(status)] || (loading ? "检查中" : "未知")}</Tag></div>)}</div><div className="mt-3 rounded-xl border border-dashed border-slate-200 px-4 py-3 text-sm text-slate-500">数据库引擎：{health?.checks.database_engine || "检查中"}　·　迁移状态：{migrationLabel}</div></Card>
    <div className="mt-6 grid gap-4 lg:grid-cols-2">
      <Card title="统一待办" extra={<Button type="link" onClick={() => void loadTodos()} loading={todoLoading}>刷新</Button>}><div className="mb-2 text-xs text-slate-400">左侧标签表示来源；“任务通知”“交办提醒”等表示该条事项的内容类型。</div><div className="mb-3 flex flex-wrap gap-2"><Select className="min-w-28" value={source} onChange={setSource} options={["全部", "任务交办", "OA 审批", "工作流审核", "邮件", "考勤异常"].map((value) => ({ value }))} /><Input className="flex-1 min-w-40" value={keyword} onChange={(event) => setKeyword(event.target.value)} placeholder="筛选事项" /></div><List size="small" loading={todoLoading} locale={{ emptyText: "当前没有待处理事项" }} dataSource={filteredTodos} renderItem={(todo) => <List.Item actions={[todo.actionable ? <Button type="link" onClick={() => void urge(todo)}>催办</Button> : null, <Button type="link" onClick={() => navigate(todo.path)}>处理</Button>]}><div><Tag color={sourceTagColor[todo.source] || "blue"}>{todo.source}</Tag>{todo.kind && <Tag color="gold">{todo.kind}</Tag>}<span className="ml-2">{todo.title}</span>{todo.priority === "high" && <Tag className="ml-2" color="red">高优先级</Tag>}</div></List.Item>} /></Card>
      <Card title="数据备份与恢复">
        {isPostgres ? <>
          <div className="rounded-xl border border-blue-100 bg-blue-50 px-4 py-3">
            <div className="font-medium text-slate-800">当前业务数据：PostgreSQL（Docker）</div>
            <p className="mb-0 mt-1 text-sm leading-6 text-slate-500">可下载直接用 Excel 打开的业务数据，也可导出 .dump 用于完整恢复。网页端不提供恢复，以避免误覆盖真实业务数据。</p>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-3"><Button type="primary" icon={<FileExcelOutlined />} onClick={() => void downloadReadableExport()}>导出可读数据（Excel）</Button><Button icon={<DatabaseOutlined />} onClick={() => void downloadBackup()}>导出完整备份（.dump）</Button></div>
          <Alert className="mt-3" type="info" showIcon message="导出说明" description="Excel 包含汇总、任务、邮件、日程、审批、知识库和知识文档工作表，可直接双击查看。为保护数据，不包含邮件正文、附件、登录票据和密钥；.dump 用于完整恢复。" />
        </> : isSqlite ? <>
          <p className="text-sm leading-6 text-slate-500">当前为本地 SQLite 调试数据。下载快照后可在开发环境导入；恢复前会校验格式并保留恢复前副本。</p>
          <div className="flex flex-wrap gap-3"><Button type="primary" icon={<DatabaseOutlined />} onClick={() => void downloadBackup()}>下载本地备份</Button><Button icon={<InboxOutlined />} onClick={() => setRestoreOpen(true)}>导入并恢复</Button></div>
        </> : <Alert type="warning" showIcon message="正在识别数据库类型" description="请先点击“重新检查”。系统确认数据源后才会显示适用的备份操作。" />}
      </Card>
    </div>
    <section className="mt-7"><div className="mb-4"><div className="text-xs font-bold tracking-widest text-[#246bfe]">管理工作台</div><h2 className="m-0 mt-1 text-2xl">从一个入口治理整个系统</h2></div><div className="grid gap-4 md:grid-cols-2">{MODULES.map(([title, desc, path, Icon]) => <Card key={title} hoverable onClick={() => navigate(path)} className="!rounded-2xl"><div className="flex items-start gap-4"><div className="rounded-xl bg-[#edf3ff] p-3 text-xl text-[#246bfe]"><Icon /></div><div><h3 className="m-0 text-base">{title}</h3><p className="mb-0 mt-2 text-sm leading-6 text-slate-500">{desc}</p><span className="mt-3 inline-block text-sm font-semibold text-[#246bfe]">进入管理 →</span></div></div></Card>)}</div></section>
    <Modal title="导入并恢复本地备份" open={restoreOpen} onCancel={() => setRestoreOpen(false)} onOk={() => void restoreBackup()} okText="确认恢复" okButtonProps={{ disabled: !restoreFile || !restoreConfirmed, loading: restoring }}><Alert type="warning" showIcon className="mb-4" message="恢复会覆盖当前本地数据" description="系统会先自动保存一份恢复前快照。仅支持开发环境 SQLite 备份。" /><Upload beforeUpload={(file) => { setRestoreFile(file); return false; }} maxCount={1} accept=".db,.sqlite,.sqlite3" onRemove={() => { setRestoreFile(null); return true; }}><Button>选择备份文件</Button></Upload><Checkbox className="mt-4" checked={restoreConfirmed} onChange={(event) => setRestoreConfirmed(event.target.checked)}>我已确认：该操作会覆盖当前本地数据</Checkbox></Modal>
  </div>;
}
