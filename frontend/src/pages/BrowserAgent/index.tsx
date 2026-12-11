/**
 * 浏览器 Agent 高级控制台（周生栋）
 * 布局：统计栏 + 工具/历史 + Agent 工作台 + 页面预览/步骤
 */
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  App as AntdApp,
  Button,
  Card,
  Col,
  Empty,
  Input,
  Progress,
  Row,
  Segmented,
  Select,
  Space,
  Steps,
  Tag,
  Timeline,
  Typography
} from "antd";
import {
  CompassOutlined,
  CopyOutlined,
  GlobalOutlined,
  LinkOutlined,
  ReloadOutlined,
  RocketOutlined,
  SearchOutlined,
  StopOutlined,
  ThunderboltOutlined
} from "@ant-design/icons";
import ReactECharts from "echarts-for-react";
import { api } from "../../services/api";
import type {
  BrowserFetchResult,
  BrowserResearchResult,
  BrowserStep,
  SearchResultItem
} from "../../services/browser";
import {
  browserFetch,
  cancelBrowserResearchTask,
  browserSearch,
  fetchBrowserStats,
  getBrowserResearchTask,
  startBrowserResearch
} from "../../services/browser";

const PRESETS = [
  "企业知识库 RAG Hybrid Search 最佳实践",
  "2024 差旅报销管理制度 参考",
  "LangGraph Multi-Agent 编排案例",
  "pgvector 向量检索 性能优化"
];

type Mode = "research" | "search" | "fetch";

function requestError(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } }; message?: string })?.response?.data?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  const errorMessage = (error as { message?: string })?.message;
  return errorMessage?.trim() || fallback;
}

export default function BrowserAgentPage() {
  const { message } = AntdApp.useApp();
  const [mode, setMode] = useState<Mode>("research");
  const [query, setQuery] = useState("");
  const [url, setUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState<SearchResultItem[]>([]);
  const [page, setPage] = useState<BrowserFetchResult | null>(null);
  const [brief, setBrief] = useState("");
  const [steps, setSteps] = useState<BrowserStep[]>([]);
  const [latency, setLatency] = useState<number>();
  const [activeUrl, setActiveUrl] = useState<string>();
  const [activeTaskId, setActiveTaskId] = useState<string>();
  const [saveKb, setSaveKb] = useState<string>();
  const [saving, setSaving] = useState(false);
  const kbQuery = useQuery({ queryKey: ["browser-kbs"], queryFn: async () =>
    (await api.get("/rag/knowledge-bases")).data.data.items });
  const savePage = async () => {
    if (!page || !saveKb) return;
    setSaving(true);
    try {
      await api.post("/browser/save-to-knowledge-base", { knowledge_base_id: saveKb,
        title: page.title || "网页资料", url: page.url, content: page.content });
      message.success("网页已提交入库，可在知识库查看解析状态");
    } catch (error) { message.error(requestError(error, "入库失败")); }
    finally { setSaving(false); }
  };
  const openHistory = async (taskId: string) => {
    try {
      const data = (await api.get(`/browser/history/${taskId}`)).data.data;
      setMode(data.action); setQuery(data.query || ""); setUrl(data.url || "");
      setResults(data.result?.results || []); setSteps(data.result?.steps || []);
      setPage(data.action === "fetch" ? data.result : data.result?.pages?.[0] || null);
      setBrief(data.result?.brief || data.result?.summary || data.error || "");
      if (data.status !== "success") message.info("已恢复任务参数，点击开始可重新执行");
    } catch (error) { message.error(requestError(error, "读取历史失败")); }
  };
  const exportReport = () => {
    const text = `# ${query || page?.title || "研究报告"}\n\n${brief}\n\n## 来源\n\n` +
      results.map((r, i) => `[${i + 1}] ${r.title}\n${r.url}`).join("\n\n") +
      (page ? `\n\n## 网页原文\n\n来源：${page.url}\n\n${page.content}` : "");
    const href = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
    const link = document.createElement("a"); link.href = href; link.download = "研究报告.md";
    link.click(); setTimeout(() => URL.revokeObjectURL(href), 1000);
  };

  const statsQuery = useQuery({
    queryKey: ["browser-stats"],
    queryFn: fetchBrowserStats,
    refetchInterval: 15000
  });

  const stats = statsQuery.data;

  const domainPie = useMemo(() => {
    const map = new Map<string, number>();
    for (const r of results) {
      const d = r.domain || "unknown";
      map.set(d, (map.get(d) || 0) + 1);
    }
    const data = [...map.entries()].map(([name, value]) => ({ name, value }));
    return {
      tooltip: { trigger: "item" },
      series: [
        {
          type: "pie",
          radius: ["45%", "70%"],
          label: { show: false },
          data: data.length ? data : [{ name: "暂无", value: 1 }]
        }
      ]
    };
  }, [results]);

  const run = async () => {
    if (mode === "fetch") {
      if (!url.trim()) {
        message.warning("请输入 URL");
        return;
      }
      setLoading(true);
      setSteps([{ step: "fetch", status: "process", message: `抓取 ${url}` }]);
      try {
        const data = await browserFetch(url.trim());
        setPage(data);
        setActiveUrl(data.url);
        setResults([]);
        setBrief(`已抓取「${data.title || data.url}」，共 ${data.char_count ?? data.content.length} 字符。`);
        setLatency(data.latency_ms);
        setSteps([
          { step: "fetch", status: "success", message: `抓取成功：${data.title || data.url}`, url: data.url }
        ]);
        statsQuery.refetch();
      } catch (error) {
        const detail = requestError(error, "页面抓取失败");
        message.error(detail);
        setSteps([{ step: "fetch", status: "failed", message: detail }]);
      } finally {
        setLoading(false);
      }
      return;
    }

    if (!query.trim()) {
      message.warning("请输入研究/搜索问题");
      return;
    }

    setLoading(true);
    setPage(null);
    setBrief("");
    setActiveUrl(undefined);
    setSteps([{ step: "plan", status: "process", message: "任务规划中…" }]);

    try {
      if (mode === "search") {
        setSteps([
          { step: "plan", status: "success", message: "执行联网搜索" },
          { step: "search", status: "process", message: "检索中…" }
        ]);
        const data = await browserSearch(query.trim(), 8);
        setResults(data.results || []);
        setBrief(data.summary || "");
        setLatency(data.latency_ms);
        setSteps([
          { step: "plan", status: "success", message: "执行联网搜索" },
          {
            step: "search",
            status: (data.result_count ?? data.results.length) ? "success" : "failed",
            message: (data.result_count ?? data.results.length)
              ? `检索完成，共 ${data.result_count ?? data.results.length} 条相关结果`
              : "未找到相关结果，请调整关键词后重试"
          }
        ]);
      } else {
        setSteps([
          { step: "plan", status: "process", message: "规划联网研究任务" },
          { step: "search", status: "wait", message: "等待搜索" },
          { step: "fetch", status: "wait", message: "等待抓取" },
          { step: "synthesize", status: "wait", message: "等待摘要" }
        ]);
        const created = await startBrowserResearch(query.trim(), {
          maxResults: 6,
          fetchTop: 3
        });
        setActiveTaskId(created.task_id);
        let task = created;
        while (task.status === "queued" || task.status === "running") {
          await new Promise((resolve) => window.setTimeout(resolve, 700));
          task = await getBrowserResearchTask(created.task_id);
          setSteps((prev) => [
            ...prev.filter((item) => item.step !== "runtime"),
            { step: "runtime", status: "process", message: task.message }
          ]);
        }
        if (task.status === "cancelled") throw new Error("研究任务已取消");
        if (task.status !== "completed" || !task.result) throw new Error(task.message || "研究任务失败");
        const data: BrowserResearchResult = task.result;
        setResults(data.results || []);
        setBrief(data.brief || "");
        setSteps(data.steps || []);
        setLatency(data.latency_ms);
        if (data.pages?.[0]) {
          setPage(data.pages[0]);
          setActiveUrl(data.pages[0].url);
        }
      }
      statsQuery.refetch();
    } catch (error) {
      const detail = requestError(
        error,
        mode === "research" ? "研究任务失败，请稍后重试" : "搜索失败，请稍后重试"
      );
      if (detail === "研究任务已取消") return;
      message.error(detail);
      setSteps((prev) => [
        ...prev.filter((s) => s.status === "success"),
        { step: "error", status: "failed", message: detail }
      ]);
    } finally {
      setLoading(false);
      setActiveTaskId(undefined);
    }
  };

  const cancelResearch = async () => {
    if (!activeTaskId) return;
    await cancelBrowserResearchTask(activeTaskId);
    setLoading(false);
    setActiveTaskId(undefined);
    setSteps((prev) => [
      ...prev.filter((item) => item.status === "success"),
      { step: "cancel", status: "failed", message: "任务已取消" }
    ]);
    message.info("研究任务已取消");
  };

  const openFetch = async (target: string) => {
    setUrl(target);
    setMode("fetch");
    setLoading(true);
    try {
      const data = await browserFetch(target);
      setPage(data);
      setActiveUrl(data.url);
      setLatency(data.latency_ms);
      message.success("已抓取页面正文");
      statsQuery.refetch();
    } catch (error) {
      message.error(requestError(error, "抓取失败"));
    } finally {
      setLoading(false);
    }
  };

  const copyBrief = async () => {
    if (!brief) return;
    try {
      await navigator.clipboard.writeText(brief);
      message.success("已复制摘要");
    } catch {
      message.error("复制失败");
    }
  };

  const stepItems = steps.map((s) => ({
    title: s.step,
    description: s.message,
    status:
      s.status === "success"
        ? ("finish" as const)
        : s.status === "failed"
          ? ("error" as const)
          : s.status === "process"
            ? ("process" as const)
            : ("wait" as const)
  }));

  return (
    <div className="space-y-4">
      <div className="flex items-end justify-between" data-coach="browser-page-title">
        <div>
          <Typography.Title level={3} className="!mb-1">
            浏览器 Agent
          </Typography.Title>
          <Typography.Text type="secondary">
            周生栋 · 联网搜索 / 页面抓取 / 一键研究 · 可与 RAG 组合做综合问答
          </Typography.Text>
        </div>
        <Button icon={<ReloadOutlined />} onClick={() => statsQuery.refetch()}>
          刷新统计
        </Button>
      </div>

      <Row gutter={[16, 16]}>
        {[
          { title: "联网搜索次数", value: stats?.search_count ?? 0, icon: <SearchOutlined /> },
          { title: "页面抓取次数", value: stats?.fetch_count ?? 0, icon: <LinkOutlined /> },
          { title: "研究任务次数", value: stats?.research_count ?? 0, icon: <RocketOutlined /> },
          {
            title: "最近耗时",
            value: `${stats?.last_latency_ms ?? latency ?? 0} ms`,
            icon: <ThunderboltOutlined />
          }
        ].map((item) => (
          <Col xs={24} sm={12} lg={6} key={item.title}>
            <Card className="shadow-sm border-slate-100" styles={{ body: { padding: "16px 20px" } }}>
              <div className="flex items-center justify-between text-slate-500 text-sm">
                <span>{item.title}</span>
                <span className="text-blue-500">{item.icon}</span>
              </div>
              <div className="text-2xl font-semibold mt-1 text-slate-800">{item.value}</div>
              <div className="text-xs text-slate-400 mt-2">
                Agent 状态：
                <span className="text-emerald-600 ml-1">{stats?.status === "online" ? "在线" : "未知"}</span>
                {stats?.playwright_available ? (
                  <span className="ml-2">
                    Playwright：
                    <span className={stats.playwright_enabled ? "text-emerald-600" : "text-amber-600"}>
                      {stats.playwright_enabled ? "已启用" : "可用未启用"}
                    </span>
                  </span>
                ) : (
                  <span className="ml-2 text-slate-400">Playwright：未安装</span>
                )}
              </div>
            </Card>
          </Col>
        ))}
      </Row>

      <Row gutter={[16, 16]} align="stretch">
        {/* 左：模式 / 预设 / 历史 */}
        <Col xs={24} xl={5}>
          <div className="space-y-4">
            <Card title="任务模式" size="small" className="shadow-sm" data-coach="browser-mode">
              <Segmented
                block
                value={mode}
                onChange={(v) => setMode(v as Mode)}
                options={[
                  { label: "研究", value: "research" },
                  { label: "搜索", value: "search" },
                  { label: "抓取", value: "fetch" }
                ]}
              />
              <div className="text-xs text-slate-400 mt-3 leading-5">
                {mode === "research" && "搜索 → 抓取 Top 页面 → 生成研究摘要"}
                {mode === "search" && "仅返回搜索引擎结果列表"}
                {mode === "fetch" && "直接抓取指定 URL 正文"}
              </div>
            </Card>

            <Card title="快捷问题" size="small" className="shadow-sm">
              <div className="space-y-2">
                {PRESETS.map((p) => (
                  <button
                    key={p}
                    type="button"
                    className="w-full text-left text-xs px-3 py-2 rounded-lg border border-slate-100 hover:border-blue-300 hover:bg-blue-50 transition"
                    onClick={() => {
                      setMode("research");
                      setQuery(p);
                    }}
                  >
                    {p}
                  </button>
                ))}
              </div>
            </Card>

            <Card title="最近任务" size="small" className="shadow-sm">
              {(stats?.history || []).length === 0 ? (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无记录" />
              ) : (
                <Timeline
                  className="!mt-2"
                  items={(stats?.history || []).slice(0, 6).map((h) => ({
                    color: h.status === "success" ? "green" : "red",
                    children: (
                      <div className="text-xs">
                        <Tag>{h.action}</Tag>
                        <div className="truncate mt-1 text-slate-600">{h.query}</div>
                        <div className="text-slate-400">{h.latency_ms ?? "-"} ms</div>
                        <Button type="link" size="small" onClick={() => void openHistory(h.task_id)}>{h.status === "success" ? "打开结果" : "恢复参数并重试"}</Button>
                      </div>
                    )
                  }))}
                />
              )}
            </Card>
          </div>
        </Col>

        {/* 中：工作台 */}
        <Col xs={24} xl={12}>
          <Card className="shadow-sm h-full" size="small" title="Agent 工作台">
            <div className="space-y-3">
              {mode === "fetch" ? (
                <Space.Compact className="w-full">
                  <Input
                    prefix={<LinkOutlined />}
                    placeholder="https://example.com/docs"
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    onPressEnter={() => void run()}
                  />
                  <Button type="primary" loading={loading} onClick={() => void run()} icon={<GlobalOutlined />}>
                    抓取
                  </Button>
                </Space.Compact>
              ) : (
                <div className="border border-slate-200 rounded-xl p-2 bg-white" data-coach="browser-query">
                  <Input.TextArea
                    variant="borderless"
                    autoSize={{ minRows: 2, maxRows: 4 }}
                    placeholder={
                      mode === "research"
                        ? "描述你想联网研究的问题，例如：公司差旅报销行业惯例是什么？"
                        : "输入搜索关键词…"
                    }
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    onPressEnter={(e) => {
                      if (!e.shiftKey) {
                        e.preventDefault();
                        void run();
                      }
                    }}
                  />
                  <div className="flex justify-between items-center px-1 pb-1">
                    <Typography.Text type="secondary" className="text-xs">
                      {mode === "research" ? "深度研究（搜索+抓取+摘要）" : "快速搜索"}
                      {latency != null ? ` · 上次 ${latency} ms` : ""}
                    </Typography.Text>
                    <Button
                      data-coach="browser-run"
                      type={activeTaskId ? "default" : "primary"}
                      danger={!!activeTaskId}
                      icon={activeTaskId ? <StopOutlined /> : mode === "research" ? <RocketOutlined /> : <SearchOutlined />}
                      loading={loading && !activeTaskId}
                      onClick={() => activeTaskId ? void cancelResearch() : void run()}
                    >
                      {activeTaskId ? "取消任务" : mode === "research" ? "开始研究" : "搜索"}
                    </Button>
                  </div>
                </div>
              )}

              {!!stepItems.length && (
                <Card size="small" type="inner" title="执行步骤">
                  <Steps size="small" items={stepItems} direction="vertical" />
                  {loading && <Progress percent={66} status="active" showInfo={false} className="mt-2" />}
                </Card>
              )}

              {brief && (
                <Card
                  size="small"
                  type="inner"
                  title={mode === "research" ? "研究摘要" : "结果摘要"}
                  extra={
                    <Space><Button type="link" size="small" onClick={exportReport}>导出报告</Button>
                    <Button type="link" size="small" icon={<CopyOutlined />} onClick={() => void copyBrief()}>
                      复制
                    </Button>
                    </Space>
                  }
                >
                  <Typography.Paragraph className="whitespace-pre-wrap !mb-0 text-sm leading-6">
                    {brief}
                  </Typography.Paragraph>
                </Card>
              )}

              <Card size="small" type="inner" title={`搜索结果（${results.length}）`} data-coach="browser-results">
                {results.length === 0 ? (
                  <Empty description={brief || "执行搜索或研究后显示结果"} />
                ) : (
                  <div className="space-y-3 max-h-80 overflow-y-auto pr-1">
                    {results.map((item) => (
                      <div
                        key={`${item.rank}-${item.url}`}
                        className={`rounded-xl border px-3 py-3 ${
                          activeUrl === item.url ? "border-blue-400 bg-blue-50/50" : "border-slate-100 bg-slate-50/60"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <a
                              href={item.url}
                              target="_blank"
                              rel="noreferrer"
                              className="text-sm font-medium text-blue-700 hover:underline"
                            >
                              {item.rank ? `${item.rank}. ` : ""}
                              {item.title}
                            </a>
                            <div className="text-[11px] text-emerald-700 mt-0.5 truncate">
                              {item.domain || item.url}
                            </div>
                            <div className="text-xs text-slate-500 mt-1 leading-5">{item.snippet}</div>
                          </div>
                          <Button size="small" icon={<CompassOutlined />} onClick={() => void openFetch(item.url)}>
                            抓取
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </div>
          </Card>
        </Col>

        {/* 右：预览 / 分布 */}
        <Col xs={24} xl={7}>
          <div className="space-y-4">
            <Card title="页面预览" size="small" className="shadow-sm" data-coach="browser-preview">
              {!page ? (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="抓取页面后在此预览" />
              ) : (
                <div className="space-y-2">
                  <div className="text-sm font-medium">{page.title || "无标题"}</div>
                  <div className="text-[11px] text-slate-400 break-all">{page.url}</div>
                  <Select className="w-full" placeholder="选择入库目标" value={saveKb} onChange={setSaveKb}
                    options={(kbQuery.data || []).map((kb: {id: string; name: string}) => ({value: kb.id, label: kb.name}))} />
                  <Button disabled={!saveKb} loading={saving} onClick={() => void savePage()}>保存正文到知识库</Button>
                  <Space size={4} wrap>
                    <Tag>{page.domain || "web"}</Tag>
                    <Tag color="blue">{page.char_count ?? page.content.length} 字符</Tag>
                    {page.latency_ms != null && <Tag color="purple">{page.latency_ms} ms</Tag>}
                  </Space>
                  <Typography.Paragraph className="whitespace-pre-wrap text-xs max-h-56 overflow-auto bg-slate-50 rounded-lg p-3 !mb-0">
                    {page.content}
                  </Typography.Paragraph>
                  {!!page.outbound_links?.length && (
                    <div>
                      <div className="text-xs text-slate-400 mb-1">外链预览</div>
                      <div className="space-y-1 max-h-24 overflow-auto">
                        {page.outbound_links.slice(0, 5).map((l) => (
                          <a key={l} href={l} target="_blank" rel="noreferrer" className="block text-[11px] truncate">
                            {l}
                          </a>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </Card>

            <Card title="来源域名分布" size="small" className="shadow-sm">
              {results.length ? (
                <ReactECharts style={{ height: 180 }} option={domainPie} />
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="搜索后显示真实来源分布" />
              )}
            </Card>

            <Card title="与 RAG 协同" size="small" className="shadow-sm">
              <Typography.Paragraph type="secondary" className="text-xs !mb-2">
                第三阶段联调场景：企业综合问答 = AI 助手判断来源 → RAG / Browser → 带引用回答。
              </Typography.Paragraph>
              <Tag color="processing">browser_agent</Tag>
              <Tag>TaskResult</Tag>
              <Tag>research / search / fetch</Tag>
            </Card>
          </div>
        </Col>
      </Row>
    </div>
  );
}
