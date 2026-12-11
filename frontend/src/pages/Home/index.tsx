import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ApartmentOutlined,
  AppstoreOutlined,
  BarChartOutlined,
  ClockCircleOutlined,
  DatabaseOutlined,
  FileExcelOutlined,
  FilePptOutlined,
  FileSearchOutlined,
  FileTextOutlined,
  MailOutlined,
  RobotOutlined,
  ReloadOutlined,
  SearchOutlined,
  SendOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { Button, Card, Col, Input, Pagination, Row, Skeleton, Tag, Typography } from "antd";
import ReactECharts from "echarts-for-react";

import { getHomeStats, type HomeStats } from "../../services/home";
import { useAuthStore } from "../../stores/auth";

const workflowSteps = [
  { label: "触发事件", desc: "收到邮件", icon: "📧" },
  { label: "AI 识别", desc: "识别内容", icon: "🤖" },
  { label: "审批", desc: "人工/自动审批", icon: "👤" },
  { label: "执行", desc: "处理任务", icon: "⚙️" },
  { label: "通知", desc: "消息通知", icon: "🔔" },
  { label: "归档", desc: "存档完成", icon: "📁" },
];

const capabilities = [
  {
    title: "AI 知识库 (RAG)",
    desc: "企业知识统一管理，检索增强生成，精准回答业务问题",
    icon: <DatabaseOutlined className="text-3xl" />,
    accent: "#2457E6",
    iconColor: "#246BFE",
    path: "/rag",
  },
  {
    title: "智能处理 / 待审",
    desc: "邮件智能处理后的待审与运行结果，流程配置在二级入口",
    icon: <ApartmentOutlined className="text-3xl" />,
    accent: "#13A47B",
    iconColor: "#12B886",
    path: "/workflow",
  },
  {
    title: "任务交办",
    desc: "PC 派发 / 接收工作台；聊天催办仍以小程序为主",
    icon: <SendOutlined className="text-3xl" />,
    accent: "#7A3E1D",
    iconColor: "#9A5B2E",
    path: "/dispatch",
  },
  {
    title: "复杂任务 / 协同",
    desc: "一句话拆给多 Agent，看结果与待裁决，不必先碰拓扑图",
    icon: <ThunderboltOutlined className="text-3xl" />,
    accent: "#6D5BD0",
    iconColor: "#845EF7",
    path: "/multi-agent",
  },
  {
    title: "考勤中心",
    desc: "打卡签到、补卡审批与团队出勤一站式管理",
    icon: <ClockCircleOutlined className="text-3xl" />,
    accent: "#0B7285",
    iconColor: "#1098AD",
    path: "/attendance",
  },
];

const agentLinks = [
  { label: "AI 办公助手", desc: "智能生成文档、报告、邮件等", icon: <RobotOutlined />, path: "/assistant" },
  { label: "Excel Agent", desc: "数据处理、分析、报表生成", icon: <FileExcelOutlined />, path: "/excel" },
  { label: "PPT Agent", desc: "智能生成 PPT 演示文稿", icon: <FilePptOutlined />, path: "/ppt" },
  { label: "数据分析", desc: "数据洞察、可视化分析", icon: <BarChartOutlined />, path: "/data" },
  { label: "浏览器 Agent", desc: "自动化浏览器操作", icon: <FileSearchOutlined />, path: "/browser-agent" },
  { label: "更多能力", desc: "探索更多 AI 能力", icon: <AppstoreOutlined />, path: "/assistant" },
];

const statusColor: Record<string, string> = {
  success: "#12B886",
  running: "#246BFE",
  waiting_human: "#D99418",
  waiting: "#D99418",
  failed: "#FA5252",
};
const statusLabel: Record<string, string> = {
  success: "成功",
  running: "运行中",
  waiting_human: "等待审核",
  waiting: "等待中",
  failed: "失败",
};

function formatBytes(bytes: number): string {
  if (bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`;
}

export default function HomePage() {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const [prompt, setPrompt] = useState("");
  const [stats, setStats] = useState<HomeStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [taskPage, setTaskPage] = useState(1);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  const fetchStats = useCallback(() => {
    setLoading(true);
    setError(null);
    getHomeStats()
      .then((data) => {
        setStats(data);
        setLastUpdated(new Date());
      })
      .catch((err) => {
        console.error("[Home] fetchStats failed:", err);
        const detail =
          err?.response?.data?.detail ||
          err?.message ||
          "请稍后重试";
        setError(`首页数据加载失败：${String(detail)}`);
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    fetchStats();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") fetchStats();
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [fetchStats]);
  useEffect(() => { setTaskPage(1); }, [stats]);

  const k = stats?.kpis;
  const modules = stats?.modules;

  const kpis = useMemo(
    () => [
      { key: "done", title: "已完成任务", value: k?.done_tasks ?? 0, icon: <FileTextOutlined />, color: "#2457E6", bg: "#edf3ff" },
      { key: "pending", title: "待处理任务", value: k?.pending_tasks ?? 0, icon: <ApartmentOutlined />, color: "#D99418", bg: "#fff7e8" },
      { key: "runs", title: "Agent 运行次数", value: modules?.agent_runs ?? 0, icon: <ThunderboltOutlined />, color: "#6D5BD0", bg: "#f2efff" },
      { key: "workflows", title: "自动化流程", value: modules?.workflows ?? 0, icon: <RobotOutlined />, color: "#13A47B", bg: "#eaf9f4" },
      { key: "docs", title: "知识库文档", value: modules?.rag_documents ?? 0, icon: <DatabaseOutlined />, color: "#26B8C7", bg: "#e9f9fa" },
      { key: "success", title: "自动化成功率", value: `${modules?.automation_success_rate ?? 0}%`, icon: <BarChartOutlined />, color: "#E0527D", bg: "#fff0f5" },
    ],
    [k, modules]
  );

  const lineOption = useMemo(() => {
    const data = stats?.daily_messages ?? [];
    return {
      grid: { left: 50, right: 20, top: 40, bottom: 30 },
      tooltip: { trigger: "axis" },
      legend: { data: ["Agent 调用"], top: 0 },
      xAxis: { type: "category", data: data.map((d) => d.date), boundaryGap: false },
      yAxis: { type: "value", name: "" },
      series: [
        { name: "Agent 调用", type: "line", smooth: true, data: data.map((d) => d.count), color: "#246BFE", areaStyle: { color: "rgba(36,107,254,0.08)" } },
      ],
    };
  }, [stats]);

  const taskBarOption = useMemo(() => {
    const data = stats?.daily_tasks ?? [];
    return {
      grid: { left: 50, right: 20, top: 40, bottom: 30 },
      tooltip: { trigger: "axis" },
      legend: { data: ["任务完成"], top: 0 },
      xAxis: { type: "category", data: data.map((d) => d.date) },
      yAxis: { type: "value" },
      series: [
        { name: "任务完成", type: "bar", data: data.map((d) => d.count), color: "#246BFE", barWidth: 20, itemStyle: { borderRadius: [4, 4, 0, 0] } },
      ],
    };
  }, [stats]);

  const agentPieOption = useMemo(() => {
    const palette = ["#246BFE", "#12B886", "#845EF7", "#F59F00", "#91CAFF", "#ADB5BD"];
    const rows =
      stats?.agent_usage?.length
        ? stats.agent_usage
        : [
            { name: "办公助手", value: k?.total_messages ?? 0, color: "#246BFE" },
            { name: "文件上传", value: k?.total_files ?? 0, color: "#845EF7" },
            { name: "产物生成", value: k?.total_artifacts ?? 0, color: "#F59F00" },
            { name: "任务协作", value: k?.total_tasks ?? 0, color: "#12B886" },
          ].filter((x) => x.value > 0);
    const data = (rows.length ? rows : [{ name: "暂无数据", value: 1, color: "#CED4DA" }]).map(
      (row, i) => ({
        name: row.name,
        value: row.value,
        itemStyle: { color: row.color || palette[i % palette.length] },
      })
    );
    return {
      tooltip: { trigger: "item" },
      legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
      series: [
        {
          type: "pie",
          radius: ["40%", "65%"],
          center: ["50%", "45%"],
          label: { show: false },
          data,
        },
      ],
    };
  }, [stats, k]);

  const taskStatusOption = useMemo(() => {
    const done = k?.done_tasks ?? 0;
    const pending = k?.pending_tasks ?? 0;
    return {
      tooltip: { trigger: "item" },
      legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
      series: [
        {
          type: "pie",
          radius: ["40%", "65%"],
          center: ["50%", "45%"],
          label: { show: false },
          data: [
            { name: "成功", value: done, itemStyle: { color: "#12B886" } },
            { name: "运行中", value: pending, itemStyle: { color: "#246BFE" } },
            { name: "等待中", value: 0, itemStyle: { color: "#F59F00" } },
            { name: "失败", value: 0, itemStyle: { color: "#FA5252" } },
          ],
        },
      ],
    };
  }, [k]);

  const healthOption = useMemo(
    () => ({
      series: [
        {
          type: "gauge",
          startAngle: 210,
          endAngle: -30,
          min: 0,
          max: 100,
          radius: "90%",
          center: ["50%", "60%"],
          progress: { show: true, width: 14, itemStyle: { color: "#246BFE" } },
          axisLine: { lineStyle: { width: 14, color: [[1, "#e8eef7"]] } },
          axisTick: { show: false },
          splitLine: { show: false },
          axisLabel: { show: false },
          pointer: { show: false },
          title: { show: true, offsetCenter: [0, "30%"], fontSize: 12, color: "#999" },
          detail: { valueAnimation: true, fontSize: 28, fontWeight: 600, offsetCenter: [0, "-5%"], color: "#172033", formatter: "{value}" },
          data: [{ value: modules?.automation_success_rate ?? 0, name: "成功率" }],
        },
      ],
    }),
    [modules?.automation_success_rate]
  );

  const goChat = () => {
    const q = prompt.trim();
    navigate(q ? `/assistant?q=${encodeURIComponent(q)}` : "/assistant");
  };

  const recentTasks = stats?.recent_tasks ?? [];
  const recentActivities = stats?.activity_feed?.length
    ? stats.activity_feed
    : recentTasks.map((item, index) => ({
        id: `task-${index}`,
        module: "workflow" as const,
        title: item.name,
        status: item.status,
        time: item.time,
        path: "/assistant",
      }));
  const pageSize = 5;
  const pagedTasks = recentActivities.slice((taskPage - 1) * pageSize, taskPage * pageSize);

  return (
    <div className="home-page pb-3 space-y-6 max-w-[1440px] mx-auto">
      {/* ── 顶部问候 + 搜索 ── */}
      <section className="home-command-panel">
        <div className="home-command-main flex items-center justify-between">
          <div>
            <div className="home-eyebrow">ENTERPRISE COMMAND CENTER</div>
            <Typography.Title level={2} className="!mb-1 !mt-2 !text-white !tracking-[-0.02em]">
              智能办公工作台
            </Typography.Title>
            <Typography.Paragraph className="!mb-0 !text-slate-400">
              {user?.name ? `${user.name}，` : ""}从邮件与待办入手，让智能处理与协同结果落到日常工作
            </Typography.Paragraph>
          </div>
          <div className="flex-1 max-w-2xl ml-10">
            <Input
              size="large"
              prefix={<SearchOutlined className="text-slate-500" />}
              placeholder="今天需要 AI 帮你完成什么？"
              value={prompt}
              onChange={(e: React.ChangeEvent<HTMLInputElement>) => setPrompt(e.target.value)}
              onPressEnter={goChat}
              className="home-command-input"
              suffix={
                <Button type="primary" className="!rounded-lg !h-9 !px-5" onClick={goChat}>
                  创建任务
                </Button>
              }
            />
          </div>
        </div>
        <div className="home-quick-actions flex flex-wrap gap-2">
          {[
            { label: "写文档", icon: <FileTextOutlined />, path: `/assistant?q=${encodeURIComponent("请帮我写一份完整周报")}` },
            { label: "分析 Excel", icon: <FileExcelOutlined />, path: "/excel" },
            { label: "查询知识库", icon: <DatabaseOutlined />, path: "/rag" },
            { label: "待审中心", icon: <ApartmentOutlined />, path: "/workflow" },
            { label: "处理邮件", icon: <MailOutlined />, path: "/email" },
            { label: "更多工具", icon: <AppstoreOutlined />, path: "/assistant" },
          ].map((item) => (
            <button
              key={item.label}
              type="button"
              onClick={() => navigate(item.path)}
              className="home-quick-action"
            >
              {item.icon}
              {item.label}
            </button>
          ))}
          <div className="home-agent-pulse ml-auto">
            <span className="home-agent-pulse-dot" />
            <span>{lastUpdated ? `${lastUpdated.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })} 已同步` : "正在同步数据"}</span>
            <button type="button" onClick={fetchStats} disabled={loading} className="home-pulse-refresh" aria-label="刷新工作台数据">
              <ReloadOutlined spin={loading} />
            </button>
          </div>
        </div>
      </section>

      {/* ── 错误提示 ── */}
      {error && (
        <div className="rounded-xl bg-red-50 border border-red-200 px-5 py-4 flex items-center justify-between">
          <span className="text-red-600 text-sm">{error}</span>
          <Button size="small" danger onClick={fetchStats}>重试</Button>
        </div>
      )}

      {/* ── KPI 卡片 ── */}
      <Row gutter={[14, 14]}>
        {loading
          ? Array.from({ length: 6 }).map((_, i) => (
              <Col xs={12} md={8} xl={4} key={i}>
                <Card className="home-kpi-card" styles={{ body: { padding: 18 } }}>
                  <Skeleton active paragraph={{ rows: 1 }} />
                </Card>
              </Col>
            ))
          : kpis.map((kpi) => (
              <Col data-coach={`home-${kpi.key}`} xs={12} md={8} xl={4} key={kpi.key}>
                <Card className="home-kpi-card" styles={{ body: { padding: "18px 16px" } }}>
                  <div className="flex items-center gap-3">
                    <div className="home-kpi-icon" style={{ background: kpi.bg, color: kpi.color }}>
                      {kpi.icon}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="text-xs text-slate-400 truncate">{kpi.title}</div>
                      <div className="home-kpi-value">
                        {typeof kpi.value === "number" ? kpi.value.toLocaleString() : kpi.value}
                      </div>
                    </div>
                  </div>
                </Card>
              </Col>
            ))}
      </Row>

      {/* ── 核心能力中心 ── */}
      <div>
        <div className="home-section-heading">
          <div><span>CAPABILITIES</span><Typography.Title level={4} className="!mb-0 !mt-1">核心能力中心</Typography.Title></div>
          <div className="text-xs text-slate-400">聚合企业知识、自动化流程与多智能体协同</div>
        </div>
        <Row gutter={[14, 14]}>
          {capabilities.map((c) => (
            <Col xs={24} md={8} key={c.title}>
              <div
                className="home-capability-card"
                style={{ "--cap-accent": c.accent } as React.CSSProperties}
                onClick={() => navigate(c.path)}
              >
                <div className="flex items-start gap-4">
                  <div className="home-capability-icon" style={{ color: c.iconColor }}>
                    {c.icon}
                  </div>
                  <div className="flex-1">
                    <div className="font-semibold text-[#172033] text-base">{c.title}</div>
                    <div className="text-xs text-slate-500 mt-1 leading-relaxed">{c.desc}</div>
                    <Button type="link" className="!px-0 !mt-2 !text-sm">
                      进入工作区 →
                    </Button>
                  </div>
                </div>
              </div>
            </Col>
          ))}
        </Row>
        <div className="mt-3 flex flex-wrap gap-2">
          {agentLinks.map((a) => (
            <div
              key={a.label}
              className="home-agent-link flex items-center gap-2 px-3 py-2 cursor-pointer text-sm"
              onClick={() => navigate(a.path)}
            >
              <span className="text-base">{a.icon}</span>
              <div>
                <div className="font-medium text-[#172033]">{a.label}</div>
                <div className="text-[10px] text-slate-400">{a.desc}</div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* ── 工作流监控 + 最近任务 ── */}
      <Row gutter={[14, 14]}>
        <Col xs={24} lg={14}>
          <Card title="工作流监控" className="!rounded-xl !border-[#e8eef7] shadow-sm">
            <div className="flex items-center justify-between gap-1 overflow-x-auto pb-2">
              {workflowSteps.map((step, idx) => (
                <div key={step.label} className="flex items-center gap-1 min-w-fit">
                  <div className="text-center">
                    <div className="text-lg">{step.icon}</div>
                    <div className="text-[10px] font-medium text-[#172033]">{step.label}</div>
                    <div className="text-[9px] text-slate-400">{step.desc}</div>
                  </div>
                  {idx < workflowSteps.length - 1 && <span className="text-slate-300 mx-1">→</span>}
                </div>
              ))}
            </div>
            <div className="mt-4 grid grid-cols-4 gap-3 text-center">
              {[
                ["流程数量", modules?.workflows ?? 0],
                ["运行次数", modules?.workflow_runs ?? 0],
                ["Agent 调用", modules?.agent_runs ?? 0],
                ["成功率", `${modules?.workflow_success_rate ?? 0}%`],
              ].map(([label, value]) => (
                <div key={String(label)} className="rounded-lg bg-[#f7f9fc] py-3">
                  <div className="text-lg font-semibold text-[#172033]">{String(value)}</div>
                  <div className="text-xs text-slate-400">{String(label)}</div>
                </div>
              ))}
            </div>
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card data-coach="home-activity"
            title="最近活动"
            className="!rounded-xl !border-[#e8eef7] shadow-sm"
            extra={<Button type="link" onClick={() => navigate("/assistant")}>查看全部 &gt;</Button>}
          >
            <div className="space-y-3 min-h-[180px]">
              {pagedTasks.length === 0 && <div className="text-sm text-slate-400 text-center py-8">运行 Agent 后，活动会集中显示在这里</div>}
              {pagedTasks.map((t) => (
                <button key={t.id} type="button" className="w-full flex items-center gap-3 text-left hover:bg-slate-50 rounded-lg px-2 py-1 transition" onClick={() => navigate(t.path)}>
                  <span className="h-2 w-2 rounded-full shrink-0" style={{ background: statusColor[t.status] ?? "#999" }} />
                  <Tag className="!m-0">{{ rag: "RAG", browser: "浏览器", workflow: "工作流", multi_agent: "多 Agent" }[t.module]}</Tag>
                  <div className="flex-1 min-w-0 truncate text-sm">{t.title}</div>
                  <Tag color={t.status === "failed" ? "error" : t.status === "running" ? "processing" : t.status.startsWith("waiting") ? "warning" : "success"}>
                    {statusLabel[t.status] ?? t.status}
                  </Tag>
                  <span className="text-xs text-slate-400 w-24 text-right">{t.time}</span>
                </button>
              ))}
            </div>
            {recentActivities.length > pageSize && (
              <div className="mt-2 text-center">
                <Pagination size="small" current={taskPage} total={recentActivities.length} pageSize={pageSize} onChange={setTaskPage} />
              </div>
            )}
          </Card>
        </Col>
      </Row>

      {/* ── 知识库概览 ── */}
      <Row gutter={[14, 14]}>
        <Col xs={24} md={24}>
          <Card title="知识库概览" className="!rounded-xl !border-[#e8eef7] shadow-sm">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-6">
              <div className="text-center">
                <div className="text-xs text-slate-400 mb-1">知识库数量</div>
                <div className="text-2xl font-semibold text-[#172033]">{modules?.knowledge_bases ?? 0}</div>
              </div>
              <div className="text-center">
                <div className="text-xs text-slate-400 mb-1">向量分块</div>
                <div className="text-2xl font-semibold text-[#172033]">{(modules?.rag_chunks ?? 0).toLocaleString()}</div>
              </div>
              <div className="text-center">
                <div className="text-xs text-slate-400 mb-1">Embedding 状态</div>
                <div className="flex items-center justify-center gap-1 mt-1">
                  <span className={`h-2 w-2 rounded-full ${modules?.rag_documents ? "bg-[#13A47B]" : "bg-slate-300"}`} />
                  <span className={`text-sm font-medium ${modules?.rag_documents ? "text-[#13A47B]" : "text-slate-400"}`}>{modules?.rag_documents ? "已就绪" : "待上传"}</span>
                </div>
              </div>
              <div className="text-center">
                <div className="text-xs text-slate-400 mb-1">GraphRAG 状态</div>
                <div className="flex items-center justify-center gap-1 mt-1">
                  <span className={`h-2 w-2 rounded-full ${modules?.rag_chunks ? "bg-[#13A47B]" : "bg-slate-300"}`} />
                  <span className={`text-sm font-medium ${modules?.rag_chunks ? "text-[#13A47B]" : "text-slate-400"}`}>{modules?.rag_chunks ? "索引可用" : "待构建"}</span>
                </div>
              </div>
            </div>
            <div className="mt-4">
              <div className="flex items-center justify-between text-xs text-slate-400 mb-1">
                <span>存储使用量</span>
                <span>{formatBytes(k?.file_size_bytes ?? 0)} / 2 TB</span>
              </div>
              <div className="h-2 bg-[#e8eef7] rounded-full overflow-hidden">
                <div
                  className="h-full bg-[#246BFE] rounded-full transition-all"
                  style={{ width: `${Math.min(((k?.file_size_bytes ?? 0) / (2 * 1024 * 1024 * 1024)) * 100, 100)}%` }}
                />
              </div>
            </div>
          </Card>
        </Col>
      </Row>

      {/* ── 数据概览（4 图表） ── */}
      <Row gutter={[14, 14]}>
        <Col xs={24} lg={8}>
          <Card title="Agent 调用趋势（近7天）" className="!rounded-xl !border-[#e8eef7] shadow-sm">
            <ReactECharts style={{ height: 220 }} option={lineOption} />
          </Card>
        </Col>
        <Col xs={24} lg={8}>
          <Card title="任务新增趋势（近7天）" className="!rounded-xl !border-[#e8eef7] shadow-sm">
            <ReactECharts style={{ height: 220 }} option={taskBarOption} />
          </Card>
        </Col>
        <Col xs={24} lg={8}>
          <Row gutter={[14, 14]}>
            <Col xs={12}>
          <Card title="Agent 类型占比" className="!rounded-xl !border-[#e8eef7] shadow-sm" styles={{ body: { padding: "12px" } }}>
                <ReactECharts style={{ height: 180 }} option={agentPieOption} />
              </Card>
            </Col>
            <Col xs={12}>
              <Card title="任务状态分布" className="!rounded-xl !border-[#e8eef7] shadow-sm" styles={{ body: { padding: "12px" } }}>
                <ReactECharts style={{ height: 180 }} option={taskStatusOption} />
              </Card>
            </Col>
          </Row>
          <Card title="自动化成功率" className="!rounded-xl !border-[#e8eef7] shadow-sm mt-[14px]">
            <ReactECharts style={{ height: 160 }} option={healthOption} />
          </Card>
        </Col>
      </Row>

      {/* ── 系统运行状态 ── */}
      <div className="rounded-xl bg-white border border-[#e8eef7] px-4 py-3 flex flex-wrap gap-x-8 gap-y-2 text-xs text-slate-500">
        <div className="flex items-center gap-2">
          <span className="font-medium">今日消息</span>
          <span className="text-[#2457E6] font-semibold">{k?.today_messages ?? 0}</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="font-medium">RAG 查询</span>
          <span className="text-[#13A47B] font-semibold">{modules?.rag_queries ?? 0}</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="font-medium">浏览器任务</span>
          <span className="text-[#26B8C7] font-semibold">{modules?.browser_runs ?? 0}</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="font-medium">工作流运行</span>
          <span className="text-[#6D5BD0] font-semibold">{modules?.workflow_runs ?? 0}</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="font-medium">生成产物</span>
          <span className="text-[#D99418] font-semibold">{k?.total_artifacts ?? 0}</span>
        </div>
        <div className="ml-auto flex items-center gap-2">
          <span className="font-medium">系统时间</span>
          <span className="text-[#172033]">{new Date().toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}</span>
        </div>
      </div>
    </div>
  );
}
