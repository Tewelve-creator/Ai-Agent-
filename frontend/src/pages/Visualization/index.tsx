import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  App as AntdApp,
  Button,
  Card,
  Col,
  Empty,
  Input,
  Modal,
  Popconfirm,
  Progress,
  Row,
  Segmented,
  Select,
  Skeleton,
  Space,
  Statistic,
  Typography,
} from "antd";
import { DeleteOutlined, PlusOutlined, ReloadOutlined, SaveOutlined } from "@ant-design/icons";
import ReactECharts from "echarts-for-react";
import {
  createDashboard,
  deleteDashboard,
  fetchDashboards,
  fetchVizOverview,
  type VizDashboard,
} from "../../services/viz";
import { useUserPrefsStore } from "../../stores/userPrefs";

type ChartMode = "line" | "bar" | "pie";

function buildActivityOption(
  trend: Array<{ date: string; messages: number; tasks?: number }>,
  mode: ChartMode
) {
  if (mode === "pie") {
    const total = trend.reduce((s, d) => s + d.messages, 0);
    return {
      tooltip: { trigger: "item" },
      series: [{ type: "pie", radius: "65%", data: [{ name: "消息总量", value: total || 1 }] }],
    };
  }
  return {
    tooltip: { trigger: "axis" },
    legend: { top: 0 },
    grid: { left: 48, right: 24, top: 48, bottom: 32 },
    xAxis: { type: "category", data: trend.map((d) => d.date) },
    yAxis: { type: "value", minInterval: 1 },
    series: [
      {
        name: "消息",
        type: mode,
        smooth: mode === "line",
        areaStyle: mode === "line" ? { opacity: 0.12 } : undefined,
        itemStyle: { color: "#246BFE" },
        data: trend.map((d) => d.messages),
      },
      {
        name: "任务",
        type: mode,
        smooth: mode === "line",
        itemStyle: { color: "#12B886" },
        data: trend.map((d) => d.tasks ?? 0),
      },
    ],
  };
}

export default function VisualizationPage() {
  const { message } = AntdApp.useApp();
  const queryClient = useQueryClient();
  const refreshSec = useUserPrefsStore((s) => s.dashboard_refresh_seconds);
  const [days, setDays] = useState(7);
  const [activityChart, setActivityChart] = useState<ChartMode>("line");
  const [moduleChart, setModuleChart] = useState<ChartMode>("pie");
  const [saveOpen, setSaveOpen] = useState(false);
  const [dashName, setDashName] = useState("");

  const { data, isLoading, refetch, isFetching } = useQuery({
    queryKey: ["viz-overview", days],
    queryFn: () => fetchVizOverview(days),
    refetchInterval: refreshSec * 1000,
  });

  const dashboardsQuery = useQuery({
    queryKey: ["viz-dashboards"],
    queryFn: fetchDashboards,
  });

  const saveMut = useMutation({
    mutationFn: () => createDashboard(dashName.trim(), data?.default_widgets),
    onSuccess: () => {
      message.success("看板已保存");
      setSaveOpen(false);
      setDashName("");
      queryClient.invalidateQueries({ queryKey: ["viz-dashboards"] });
    },
    onError: () => message.error("保存失败"),
  });

  const deleteMut = useMutation({
    mutationFn: deleteDashboard,
    onSuccess: () => {
      message.success("看板已删除");
      queryClient.invalidateQueries({ queryKey: ["viz-dashboards"] });
    },
  });

  const activityOption = useMemo(
    () => buildActivityOption(data?.activity_trend ?? [], activityChart),
    [data?.activity_trend, activityChart]
  );

  const moduleOption = useMemo(() => {
    const usage = data?.module_usage ?? [];
    if (moduleChart === "bar") {
      return {
        tooltip: { trigger: "axis" },
        grid: { left: 80, right: 24, top: 16, bottom: 24 },
        xAxis: { type: "value" },
        yAxis: { type: "category", data: usage.map((x) => x.name) },
        series: [{ type: "bar", data: usage.map((x) => x.value), itemStyle: { color: "#845EF7" } }],
      };
    }
    return {
      tooltip: { trigger: "item" },
      legend: { bottom: 0 },
      series: [
        {
          type: moduleChart === "line" ? "line" : "pie",
          radius: moduleChart === "pie" ? ["42%", "68%"] : undefined,
          data: usage.map((x) => ({ name: x.name, value: x.value })),
          label: { formatter: "{b}: {c}" },
        },
      ],
    };
  }, [data?.module_usage, moduleChart]);

  const ragOption = useMemo(() => {
    const progress = data?.rag_progress ?? [];
    return {
      tooltip: { trigger: "axis" },
      grid: { left: 80, right: 24, top: 16, bottom: 24 },
      xAxis: { type: "value" },
      yAxis: { type: "category", data: progress.map((p) => p.name) },
      series: [
        {
          type: "bar",
          data: progress.map((p) => p.value),
          itemStyle: { color: "#12B886", borderRadius: [0, 6, 6, 0] },
        },
      ],
    };
  }, [data?.rag_progress]);

  const browserOption = useMemo(() => {
    const b = data?.browser_stats;
    if (!b) return null;
    return {
      tooltip: { trigger: "axis" },
      grid: { left: 48, right: 24, top: 32, bottom: 32 },
      xAxis: { type: "category", data: ["搜索", "抓取", "深度研究"] },
      yAxis: { type: "value", minInterval: 1 },
      series: [
        {
          type: "bar",
          barWidth: 40,
          itemStyle: { color: "#845EF7", borderRadius: [6, 6, 0, 0] },
          data: [b.search_count, b.fetch_count, b.research_count],
        },
      ],
    };
  }, [data?.browser_stats]);

  return (
    <div className="max-w-[1400px] mx-auto space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Typography.Title level={2} className="!mb-1">
            数据可视化
          </Typography.Title>
          <Typography.Paragraph type="secondary" className="!mb-0">
            跨模块运营看板，支持时间范围切换、图表类型切换与看板保存
          </Typography.Paragraph>
        </div>
        <Space data-coach="viz-controls" wrap>
          <Select
            value={days}
            onChange={setDays}
            options={[
              { label: "近 7 天", value: 7 },
              { label: "近 14 天", value: 14 },
              { label: "近 30 天", value: 30 },
            ]}
            style={{ width: 120 }}
          />
          <Button data-coach="viz-save" icon={<SaveOutlined />} onClick={() => setSaveOpen(true)}>
            保存看板
          </Button>
          <Button icon={<ReloadOutlined />} loading={isFetching} onClick={() => refetch()}>
            刷新
          </Button>
        </Space>
      </div>

      <Row gutter={[16, 16]}>
        {(data?.kpis ?? Array.from({ length: 6 })).map((kpi, idx) => (
          <Col xs={12} md={8} lg={4} key={kpi?.key ?? idx}>
            <Card className="!rounded-xl !border-[#e8eef7] shadow-sm h-full">
              {isLoading || !kpi ? (
                <Skeleton active paragraph={false} />
              ) : (
                <Statistic title={kpi.label} value={kpi.value} suffix={kpi.unit} />
              )}
            </Card>
          </Col>
        ))}
      </Row>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={14}>
          <Card
            title={`近 ${days} 日活跃趋势`}
            className="!rounded-xl !border-[#e8eef7] shadow-sm"
            extra={
              <Segmented
                size="small"
                value={activityChart}
                onChange={(v) => setActivityChart(v as ChartMode)}
                options={[
                  { label: "折线", value: "line" },
                  { label: "柱状", value: "bar" },
                ]}
              />
            }
          >
            {isLoading ? <Skeleton active /> : <ReactECharts option={activityOption} style={{ height: 320 }} />}
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card
            title="模块使用分布"
            className="!rounded-xl !border-[#e8eef7] shadow-sm"
            extra={
              <Segmented
                size="small"
                value={moduleChart}
                onChange={(v) => setModuleChart(v as ChartMode)}
                options={[
                  { label: "饼图", value: "pie" },
                  { label: "柱状", value: "bar" },
                ]}
              />
            }
          >
            {isLoading ? <Skeleton active /> : <ReactECharts option={moduleOption} style={{ height: 320 }} />}
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]}>
        <Col xs={24} md={12}>
          <Card title="知识库文档进度" className="!rounded-xl !border-[#e8eef7] shadow-sm">
            {isLoading ? <Skeleton active /> : <ReactECharts option={ragOption} style={{ height: 260 }} />}
          </Card>
        </Col>
        <Col xs={24} md={12}>
          <Card title="浏览器 Agent 用量" className="!rounded-xl !border-[#e8eef7] shadow-sm">
            {isLoading ? (
              <Skeleton active />
            ) : browserOption ? (
              <ReactECharts option={browserOption} style={{ height: 260 }} />
            ) : null}
          </Card>
        </Col>
      </Row>

      <Card title="任务完成率" className="!rounded-xl !border-[#e8eef7] shadow-sm">
        {isLoading ? (
          <Skeleton active />
        ) : (
          <Progress
            percent={data?.task_completion_rate ?? 0}
            strokeColor={{ from: "#246BFE", to: "#12B886" }}
            status="active"
          />
        )}
      </Card>

      <Card data-coach="viz-dashboards" title="我的看板" className="!rounded-xl !border-[#e8eef7] shadow-sm">
        {(dashboardsQuery.data ?? []).length === 0 ? (
          <Empty description="暂无保存的看板，点击「保存看板」创建" />
        ) : (
          <Row gutter={[12, 12]}>
            {(dashboardsQuery.data ?? []).map((d: VizDashboard) => (
              <Col xs={24} md={12} lg={8} key={d.id}>
                <Card
                  size="small"
                  title={d.name}
                  extra={
                    <Popconfirm title="确定删除该看板？" onConfirm={() => deleteMut.mutate(d.id)}>
                      <Button type="text" danger size="small" icon={<DeleteOutlined />} />
                    </Popconfirm>
                  }
                >
                  <div className="text-xs text-slate-400">
                    {d.widgets.length} 个组件 · 更新于 {new Date(d.updated_at * 1000).toLocaleString("zh-CN")}
                  </div>
                </Card>
              </Col>
            ))}
          </Row>
        )}
      </Card>

      <Modal
        title="保存看板"
        open={saveOpen}
        onCancel={() => setSaveOpen(false)}
        onOk={() => saveMut.mutate()}
        confirmLoading={saveMut.isPending}
        okButtonProps={{ disabled: !dashName.trim(), icon: <PlusOutlined /> }}
      >
        <Input
          placeholder="看板名称"
          value={dashName}
          onChange={(e) => setDashName(e.target.value)}
          maxLength={80}
        />
      </Modal>
    </div>
  );
}
