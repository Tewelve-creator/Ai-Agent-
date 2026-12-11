import {
  ArrowRightOutlined,
  CalendarOutlined,
  ClockCircleOutlined,
  DatabaseOutlined,
  FileDoneOutlined,
  InboxOutlined,
  ReloadOutlined,
  SearchOutlined,
  SendOutlined,
} from "@ant-design/icons";
import { Alert, Button, Empty, Input, Segmented, Spin, Tag, Tooltip, message } from "antd";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../services/api";
import "./memory.css";

type Source = "task" | "email" | "calendar" | "meeting" | "approval" | "knowledge";
type MemoryItem = { id: string; source: Source; title: string; summary: string; time: string; status: string; path: string };
type MemoryData = {
  items: MemoryItem[];
  counts: Record<Source, number>;
  pending_count: number;
  insight: string;
  source_meta: Record<Source, { label: string; color: string }>;
};

const iconBySource: Record<Source, ReactNode> = {
  task: <FileDoneOutlined />, email: <InboxOutlined />, calendar: <CalendarOutlined />,
  meeting: <ClockCircleOutlined />, approval: <SendOutlined />, knowledge: <DatabaseOutlined />,
};

export default function MemoryPage() {
  const navigate = useNavigate();
  const [data, setData] = useState<MemoryData | null>(null);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [source, setSource] = useState<"all" | Source>("all");

  const load = async (keyword = query) => {
    setLoading(true);
    try {
      const response = await api.get("/memory/overview", { params: { query: keyword } });
      setData(response.data.data);
    } catch (error: any) {
      message.error(error?.message || "工作记忆加载失败，请重试");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void load(""); }, []);

  const items = useMemo(
    () => (data?.items || []).filter((item) => source === "all" || item.source === source),
    [data, source],
  );
  const sources = (Object.keys(data?.source_meta || {}) as Source[]);

  return (
    <div className="memory-page">
      <section className="memory-hero">
        <div className="memory-orbit memory-orbit-a" /><div className="memory-orbit memory-orbit-b" />
        <div className="memory-hero-copy">
          <div className="memory-eyebrow"><span className="memory-pulse" />工作上下文图谱</div>
          <h1>企业智能记忆</h1>
          <p>自动汇集你有权限访问的工作线索，用于回溯来龙去脉与原始依据；待办处理统一在“运营与治理”中完成。</p>
        </div>
        <div className="memory-hero-panel">
          <div className="memory-hero-number">{data?.items.length || 0}</div>
          <div>条近期工作记忆</div>
          <button className="memory-hero-line memory-todo-link" onClick={() => navigate("/operations")} title="前往统一待办处理"><span>关联待办</span><b>{data?.pending_count || 0}</b><ArrowRightOutlined /></button>
        </div>
      </section>

      <section className="memory-control" aria-label="筛选工作记忆">
        <Input.Search
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onSearch={(value) => void load(value.trim())}
          placeholder="搜索主题、联系人、任务或文档"
          enterButton={<><SearchOutlined /> 进入记忆</>}
          allowClear
        />
        <Button icon={<ReloadOutlined />} loading={loading} onClick={() => void load()}>刷新</Button>
      </section>

      {data && <Alert className="memory-insight" showIcon type="info" message="系统观察" description={data.insight} />}

      <section className="memory-source-strip">
        <button className={`memory-source ${source === "all" ? "selected" : ""}`} onClick={() => setSource("all")}>
          <span>全部线索</span><b>{data?.items.length || 0}</b>
        </button>
        {sources.map((key) => (
          <button key={key} className={`memory-source ${source === key ? "selected" : ""}`} onClick={() => setSource(key)}>
            <i className={`memory-source-icon ${key}`}>{iconBySource[key]}</i>
            <span>{data?.source_meta[key].label}</span><b>{data?.counts[key] || 0}</b>
          </button>
        ))}
      </section>

      <section className="memory-ledger">
        <header><div><span className="memory-eyebrow dark">可追溯记录</span><h2>你的工作脉络</h2></div><Segmented value={source === "all" ? "全部来源" : data?.source_meta[source]?.label} options={["全部来源", ...sources.map((key) => data?.source_meta[key].label || key)]} onChange={(value) => {
          const selected = String(value); const match = sources.find((key) => data?.source_meta[key].label === selected); setSource(match || "all");
        }} /> </header>
        {loading ? <div className="memory-loading"><Spin /><span>正在整理跨模块上下文…</span></div> : items.length === 0 ? <Empty description="还没有匹配的工作记忆，先创建任务、日程或上传知识文档。" /> : (
          <div className="memory-timeline">
            {items.map((item) => <article key={item.id} className="memory-card">
              <div className={`memory-mark ${item.source}`}>{iconBySource[item.source]}</div>
              <div className="memory-card-content">
                <div className="memory-card-meta"><Tag color={data?.source_meta[item.source]?.color}>{data?.source_meta[item.source]?.label}</Tag><span>{item.time || "刚刚"}</span></div>
                <h3>{item.title}</h3><p>{item.summary}</p>
              </div>
              <div className="memory-card-action"><Tag>{item.status}</Tag><Tooltip title="查看原始上下文"><Button type="text" icon={<ArrowRightOutlined />} onClick={() => navigate(item.path)} /></Tooltip></div>
            </article>)}
          </div>
        )}
      </section>
    </div>
  );
}
