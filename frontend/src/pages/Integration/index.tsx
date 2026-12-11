import type { ReactNode } from "react";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  App as AntdApp,
  Badge,
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
  List,
  Progress,
  Row,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
} from "antd";
import {
  ApiOutlined,
  CalendarOutlined,
  CloudOutlined,
  DatabaseOutlined,
  GlobalOutlined,
  MailOutlined,
  ReloadOutlined,
  RobotOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import type { Connector, ConnectorStatus, TestLog } from "../../services/integration";
import {
  fetchIntegrations,
  testAllConnectors,
  testConnector,
} from "../../services/integration";

const statusMeta: Record<ConnectorStatus, { color: string; label: string }> = {
  connected: { color: "success", label: "已连接" },
  unconfigured: { color: "warning", label: "未配置" },
  error: { color: "error", label: "异常" },
};

const iconMap: Record<string, ReactNode> = {
  database: <DatabaseOutlined />,
  redis: <ThunderboltOutlined />,
  cloud: <CloudOutlined />,
  robot: <RobotOutlined />,
  vector: <ApiOutlined />,
  mail: <MailOutlined />,
  browser: <GlobalOutlined />,
  calendar: <CalendarOutlined />,
};

function formatTime(ts?: number) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleString("zh-CN");
}

export default function IntegrationPage() {
  const { message } = AntdApp.useApp();
  const queryClient = useQueryClient();
  const [detail, setDetail] = useState<Connector | null>(null);

  const { data, isLoading, refetch, isFetching } = useQuery({
    queryKey: ["integration"],
    queryFn: fetchIntegrations,
  });

  const testMut = useMutation({
    mutationFn: testConnector,
    onSuccess: (res) => {
      const meta = statusMeta[res.status];
      message.success(`${res.name}：${meta.label}（${res.latency_ms}ms）`);
      queryClient.invalidateQueries({ queryKey: ["integration"] });
    },
    onError: (err: Error) => message.error(err.message || "检测失败"),
  });

  const testAllMut = useMutation({
    mutationFn: testAllConnectors,
    onSuccess: (res) => {
      message.success(`全部检测完成：${res.passed}/${res.total} 已连接`);
      queryClient.invalidateQueries({ queryKey: ["integration"] });
    },
    onError: () => message.error("批量检测失败"),
  });

  const summary = data?.summary;
  const columns = [
    {
      title: "连接器",
      dataIndex: "name",
      render: (_: string, row: Connector) => (
        <Space>
          <span className="text-[#246BFE] text-lg">{iconMap[row.icon] ?? <ApiOutlined />}</span>
          <div>
            <div className="font-medium">{row.name}</div>
            <div className="text-xs text-slate-400">{row.description}</div>
          </div>
        </Space>
      ),
    },
    { title: "分类", dataIndex: "category", width: 100 },
    {
      title: "状态",
      dataIndex: "status",
      width: 110,
      render: (status: ConnectorStatus) => {
        const meta = statusMeta[status];
        return <Badge status={meta.color as "success" | "warning" | "error"} text={meta.label} />;
      },
    },
    { title: "说明", dataIndex: "message", ellipsis: true },
    {
      title: "操作",
      width: 140,
      render: (_: unknown, row: Connector) => (
        <Space>
          <Button size="small" type="link" onClick={() => setDetail(row)}>
            详情
          </Button>
          <Button data-coach="integration-test"
            size="small"
            type="link"
            loading={testMut.isPending && testMut.variables === row.id}
            onClick={() => testMut.mutate(row.id)}
          >
            检测
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <div className="max-w-[1400px] mx-auto space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Typography.Title level={2} className="!mb-1">
            系统集成
          </Typography.Title>
          <Typography.Paragraph type="secondary" className="!mb-0">
            查看平台基础设施与 AI 能力的连接状态，支持一键健康检测与配置指引
          </Typography.Paragraph>
        </div>
        <Space wrap>
          <Button
            loading={testAllMut.isPending}
            onClick={() => testAllMut.mutate()}
          >
            全部检测
          </Button>
          <Button icon={<ReloadOutlined />} loading={isFetching} onClick={() => refetch()}>
            刷新
          </Button>
        </Space>
      </div>

      <Row gutter={[16, 16]}>
        <Col xs={12} md={6}>
          <Card className="!rounded-xl !border-[#e8eef7] shadow-sm">
            <Statistic title="健康度" value={summary?.health_score ?? 0} suffix="%" loading={isLoading} />
            <Progress
              percent={summary?.health_score ?? 0}
              showInfo={false}
              strokeColor={{ from: "#246BFE", to: "#12B886" }}
              className="!mt-2"
            />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card className="!rounded-xl !border-[#e8eef7] shadow-sm">
            <Statistic title="已连接" value={summary?.connected ?? 0} valueStyle={{ color: "#12B886" }} loading={isLoading} />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card className="!rounded-xl !border-[#e8eef7] shadow-sm">
            <Statistic title="未配置" value={summary?.unconfigured ?? 0} valueStyle={{ color: "#F59F00" }} loading={isLoading} />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card className="!rounded-xl !border-[#e8eef7] shadow-sm">
            <Statistic title="异常" value={summary?.error ?? 0} valueStyle={{ color: "#FA5252" }} loading={isLoading} />
          </Card>
        </Col>
      </Row>

      <Card data-coach="integration-list"
        title="连接器列表"
        className="!rounded-xl !border-[#e8eef7] shadow-sm"
        extra={summary?.app_env ? <Tag color="blue">环境：{summary.app_env}</Tag> : null}
      >
        <Table rowKey="id" loading={isLoading} columns={columns} dataSource={data?.items ?? []} pagination={false} />
      </Card>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={14}>
          {data?.env_hints ? (
            <Card title="环境摘要（脱敏）" className="!rounded-xl !border-[#e8eef7] shadow-sm h-full">
              <Row gutter={[16, 12]}>
                {Object.entries(data.env_hints).map(([key, value]) => (
                  <Col xs={24} md={12} key={key}>
                    <div className="text-xs text-slate-400 uppercase">{key}</div>
                    <div className="font-mono text-sm text-slate-700">{value || "—"}</div>
                  </Col>
                ))}
              </Row>
            </Card>
          ) : null}
        </Col>
        <Col xs={24} lg={10}>
          <Card data-coach="integration-logs" title="最近检测日志" className="!rounded-xl !border-[#e8eef7] shadow-sm h-full">
            <List
              size="small"
              dataSource={data?.recent_logs ?? []}
              locale={{ emptyText: "暂无检测记录" }}
              renderItem={(item: TestLog) => (
                <List.Item>
                  <List.Item.Meta
                    title={
                      <Space>
                        <span>{item.name}</span>
                        <Tag color={statusMeta[item.status].color === "success" ? "green" : item.status === "error" ? "red" : "orange"}>
                          {statusMeta[item.status].label}
                        </Tag>
                      </Space>
                    }
                    description={`${item.message} · ${item.latency_ms}ms · ${formatTime(item.checked_at)}`}
                  />
                </List.Item>
              )}
            />
          </Card>
        </Col>
      </Row>

      <Drawer
        title={detail?.name}
        open={Boolean(detail)}
        onClose={() => setDetail(null)}
        width={480}
      >
        {detail ? (
          <div className="space-y-4">
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label="状态">
                <Badge
                  status={statusMeta[detail.status].color as "success" | "warning" | "error"}
                  text={statusMeta[detail.status].label}
                />
              </Descriptions.Item>
              <Descriptions.Item label="分类">{detail.category}</Descriptions.Item>
              <Descriptions.Item label="说明">{detail.message}</Descriptions.Item>
              <Descriptions.Item label="最近检测">{formatTime(detail.checked_at)}</Descriptions.Item>
            </Descriptions>

            {detail.env_keys?.length ? (
              <Card size="small" title="相关环境变量">
                <Space wrap>
                  {detail.env_keys.map((k) => (
                    <Tag key={k}>{k}</Tag>
                  ))}
                </Space>
              </Card>
            ) : null}

            {detail.setup_guide?.length ? (
              <Card size="small" title="配置指引">
                <ol className="list-decimal pl-5 space-y-2 text-sm text-slate-600">
                  {detail.setup_guide.map((step) => (
                    <li key={step}>{step}</li>
                  ))}
                </ol>
              </Card>
            ) : null}

            {detail.detail && Object.keys(detail.detail).length ? (
              <Card size="small" title="检测详情">
                <pre className="text-xs bg-slate-50 p-3 rounded overflow-auto">
                  {JSON.stringify(detail.detail, null, 2)}
                </pre>
              </Card>
            ) : null}

            <Button
              type="primary"
              block
              loading={testMut.isPending && testMut.variables === detail.id}
              onClick={() => testMut.mutate(detail.id)}
            >
              立即检测
            </Button>
          </div>
        ) : null}
      </Drawer>
    </div>
  );
}
