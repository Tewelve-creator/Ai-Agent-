// 数据分析页面（王瑞负责，第二阶段 AI 能力）
// 功能：数据清洗 / 趋势分析（环比同比）/ 智能问答（自然语言查 Excel）/ AI 洞察报告
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Alert,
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
  Spin,
  Table,
  Tag,
  Typography,
  Upload
} from "antd";
import { InboxOutlined, ReloadOutlined, SendOutlined, ThunderboltOutlined } from "@ant-design/icons";
import ReactECharts from "echarts-for-react";
import { cleanData, generateInsight, nlQuery, trendAnalysis } from "../../services/data";
import type { NlQueryResult } from "../../services/data";
import { fetchStats, uploadExcel } from "../../services/excel";
import { useExcelStore } from "../../stores/excel";

const { Dragger } = Upload;

/** ECharts 返回结构 → option */
function buildChartOption(chart: NlQueryResult["chart"]) {
  if (!chart) return null;
  return {
    tooltip: { trigger: "axis" },
    legend: { top: 0 },
    grid: { left: 56, right: 24, top: 48, bottom: 48 },
    xAxis: {
      type: "category",
      name: chart.x_column,
      data: chart.x_data ?? [],
      axisLabel: { interval: 0, rotate: 30 }
    },
    yAxis: { type: "value" },
    series: (chart.series ?? []).map((s) => ({
      name: s.name,
      type: chart.chart_type ?? "line",
      data: s.data,
      smooth: true
    }))
  };
}

/** 推荐问题（快速体验智能问答） */
const SUGGESTED_QUESTIONS = [
  "销售额的最大值",
  "各区域的销售额",
  "销售额前5",
  "每月销售额趋势",
  "产品类别有多少种",
  "销售额大于1000的有多少条"
];

export default function DataAnalysisPage() {
  const { message } = AntdApp.useApp();
  const navigate = useNavigate();
  const { fileId, fileName, sheetNames, activeSheet, setFile, setActiveSheet, reset } = useExcelStore();

  // ---- 上传状态（与 Excel 页共用同一 store，一处上传两页共享） ----
  const [uploading, setUploading] = useState(false);
  const [uploadPercent, setUploadPercent] = useState(0);

  const handleUpload = async (file: File) => {
    setUploading(true);
    setUploadPercent(0);
    try {
      const result = await uploadExcel(file, setUploadPercent);
      setFile(result.file_id, result.filename, result.sheet_names, result.active_sheet ?? undefined);
      message.success(`上传成功：${result.filename}`);
    } catch (e) {
      const err = e as { message?: string };
      message.error(
        (err?.message ?? "").includes("timeout") ? "上传超时，请稍后重试" : "上传失败，请检查文件格式（支持 .xlsx / .csv）"
      );
    } finally {
      setUploading(false);
    }
  };

  // ---- 列清单（来自基础统计接口，供趋势/清洗选列） ----
  const statsQuery = useQuery({
    queryKey: ["excel-stats", fileId, activeSheet],
    queryFn: () => fetchStats(fileId!, activeSheet),
    enabled: !!fileId && !!activeSheet
  });
  const columnOptions = (statsQuery.data?.columns ?? []).map((c) => ({ label: c.name, value: c.name }));

  // ==================== 数据清洗 ====================
  const [missingStrategy, setMissingStrategy] = useState<string>("fill_mean");
  const [missingColumns, setMissingColumns] = useState<string[]>([]);
  const [fillValue, setFillValue] = useState("0");
  const [outlierStrategy, setOutlierStrategy] = useState<string>("iqr");
  const [outlierColumns, setOutlierColumns] = useState<string[]>([]);
  const [cleanResult, setCleanResult] = useState<Awaited<ReturnType<typeof cleanData>> | null>(null);
  const cleanMutation = useMutation({
    mutationFn: () =>
      cleanData({
        file_id: fileId!,
        sheet: activeSheet,
        missing_strategy: missingStrategy as "fill_mean",
        missing_columns: missingColumns.length ? missingColumns : undefined,
        fill_value: missingStrategy === "fill_constant" ? (Number.isNaN(Number(fillValue)) ? fillValue : Number(fillValue)) : undefined,
        outlier_strategy: outlierStrategy as "iqr",
        outlier_columns: outlierColumns.length ? outlierColumns : undefined
      }),
    onSuccess: setCleanResult,
    onError: (e) => message.error(`清洗失败：${(e as { message?: string })?.message ?? "请检查参数"}`)
  });

  // ==================== 趋势分析 ====================
  const [timeColumn, setTimeColumn] = useState<string | undefined>();
  const [valueColumns, setValueColumns] = useState<string[]>([]);
  const [period, setPeriod] = useState<string>("month");
  const [trendResult, setTrendResult] = useState<Awaited<ReturnType<typeof trendAnalysis>> | null>(null);
  const trendMutation = useMutation({
    mutationFn: () =>
      trendAnalysis({
        file_id: fileId!,
        sheet: activeSheet,
        time_column: timeColumn,
        value_columns: valueColumns.length ? valueColumns : undefined,
        period: period as "month"
      }),
    onSuccess: setTrendResult,
    onError: (e) => message.error(`趋势分析失败：${(e as { message?: string })?.message ?? "请检查参数"}`)
  });

  // ==================== 智能问答 ====================
  const [question, setQuestion] = useState("");
  const [nlResult, setNlResult] = useState<NlQueryResult | null>(null);
  const nlMutation = useMutation({
    mutationFn: (q: string) => nlQuery({ file_id: fileId!, sheet: activeSheet, question: q }),
    onSuccess: setNlResult,
    onError: (e) => message.error(`查询失败：${(e as { message?: string })?.message ?? "请换个问法"}`)
  });
  const ask = (q: string) => {
    if (!q.trim()) return;
    setQuestion(q);
    nlMutation.mutate(q);
  };

  // ==================== 洞察报告 ====================
  const [insightResult, setInsightResult] = useState<Awaited<ReturnType<typeof generateInsight>> | null>(null);
  const insightMutation = useMutation({
    mutationFn: () => generateInsight({ file_id: fileId!, sheet: activeSheet }),
    onSuccess: setInsightResult,
    onError: (e) => message.error(`报告生成失败：${(e as { message?: string })?.message ?? "请检查参数"}`)
  });

  return (
    <div className="space-y-4">
      <Typography.Title level={2} className="!mb-2">数据分析</Typography.Title>
      <Typography.Paragraph type="secondary" className="!mb-0">
        基于已上传的 Excel，进行数据清洗、趋势分析（环比/同比）、自然语言查询与 AI 洞察报告。
      </Typography.Paragraph>
      <Alert
        type="info"
        showIcon
        className="!mt-3"
        message="需要「按需求生成表格」？请到 Excel Agent"
        description="本页只做已有文件的分析。用自然语言新建 Excel，请点击右侧按钮。"
        action={
          <Button type="primary" icon={<ThunderboltOutlined />} onClick={() => navigate("/excel")}>
            去 AI 生成表格
          </Button>
        }
      />

      {/* 上传区域 */}
      <Card data-coach="data-upload" title="上传 Excel 文件">
        {!fileId ? (
          <>
            <Dragger
              multiple={false}
              accept=".xlsx,.xlsm,.csv"
              disabled={uploading}
              customRequest={({ file, onError }) => {
                void handleUpload(file as File).catch(() => onError?.(new Error("上传失败")));
              }}
              showUploadList={false}
            >
              <p className="ant-upload-drag-icon">
                <InboxOutlined />
              </p>
              <p className="ant-upload-text">点击或拖拽文件到此区域上传</p>
              <p className="ant-upload-hint">支持 .xlsx / .xlsm / .csv，单个文件不超过 50MB</p>
            </Dragger>
            {uploading && <Progress percent={uploadPercent} className="mt-4" />}
          </>
        ) : (
          <div className="space-y-3">
            <Alert
              type="success"
              showIcon
              message={`当前文件：${fileName}`}
              description={`file_id：${fileId}　·　Sheet 数量：${sheetNames.length}　·　与「Excel Agent」页面共享同一份数据`}
              action={
                <Button size="small" icon={<ReloadOutlined />} onClick={reset}>
                  重新上传
                </Button>
              }
            />
            <Dragger
              multiple={false}
              accept=".xlsx,.xlsm,.csv"
              disabled={uploading}
              customRequest={({ file, onError }) => {
                void handleUpload(file as File).catch(() => onError?.(new Error("上传失败")));
              }}
              showUploadList={false}
            >
              <p className="ant-upload-text">点击或拖拽文件替换当前 Excel（会生成新的 file_id）</p>
            </Dragger>
          </div>
        )}
      </Card>

      {fileId && (
        <Card
          title="分析设置"
          extra={
            <Select
              style={{ width: 260 }}
              placeholder="选择要分析的 Sheet"
              value={activeSheet}
              options={sheetNames.map((name) => ({ label: name, value: name }))}
              onChange={setActiveSheet}
            />
          }
        >
          {/* ==================== 数据清洗 ==================== */}
          <Typography.Title level={5}>数据清洗</Typography.Title>
          <Row gutter={[16, 16]}>
            <Col xs={24} md={8}>
              <Typography.Text type="secondary">缺失值处理</Typography.Text>
              <Segmented
                block
                value={missingStrategy}
                onChange={(v) => setMissingStrategy(String(v))}
                options={[
                  { label: "均值填充", value: "fill_mean" },
                  { label: "中位数填充", value: "fill_median" },
                  { label: "常数填充", value: "fill_constant" },
                  { label: "删除行", value: "drop_rows" },
                  { label: "不处理", value: "none" }
                ]}
              />
              {missingStrategy === "fill_constant" && (
                <Input
                  className="mt-2"
                  value={fillValue}
                  onChange={(e) => setFillValue(e.target.value)}
                  placeholder="填充常数，如 0"
                />
              )}
            </Col>
            <Col xs={24} md={8}>
              <Typography.Text type="secondary">异常值检测</Typography.Text>
              <Segmented
                block
                value={outlierStrategy}
                onChange={(v) => setOutlierStrategy(String(v))}
                options={[
                  { label: "IQR 法", value: "iqr" },
                  { label: "Z-score", value: "zscore" },
                  { label: "不检测", value: "none" }
                ]}
              />
            </Col>
            <Col xs={24} md={8} className="flex items-end">
              <Button type="primary" loading={cleanMutation.isPending} onClick={() => cleanMutation.mutate()}>
                执行清洗
              </Button>
            </Col>
          </Row>

          {cleanResult && (
            <div className="mt-4 space-y-3">
              <Alert
                type="success"
                showIcon
                message={`清洗完成：填充/删除 ${cleanResult.report.missing.filled_cells} 个空值，检测到 ${cleanResult.report.outlier.detected_count} 行异常值`}
              />
              {cleanResult.outlier_rows.length > 0 && (
                <Table
                  size="small"
                  bordered
                  pagination={false}
                  rowKey="row_index"
                  title={() => "异常值行（行号从 1 开始）"}
                  dataSource={cleanResult.outlier_rows}
                  columns={[
                    { title: "行号", dataIndex: "row_index", width: 80 },
                    {
                      title: "异常值详情",
                      dataIndex: "values",
                      render: (v: Record<string, unknown>) =>
                        Object.entries(v).map(([k, val]) => (
                          <Tag key={k} color="orange">
                            {k} = {String(val)}
                          </Tag>
                        ))
                    }
                  ]}
                />
              )}
              <Table
                size="small"
                bordered
                pagination={false}
                scroll={{ x: "max-content" }}
                title={() => "清洗后数据预览（前 100 行）"}
                dataSource={cleanResult.preview.rows.map((r, i) => ({ ...r, __key: i }))}
                columns={cleanResult.preview.columns.map((c) => ({
                  key: c.key,
                  title: c.title,
                  dataIndex: c.key,
                  ellipsis: true
                }))}
              />
            </div>
          )}

          <Divider />

          {/* ==================== 趋势分析 ==================== */}
          <Typography.Title level={5}>趋势分析（环比 / 同比）</Typography.Title>
          <Row gutter={[16, 16]}>
            <Col xs={24} md={6}>
              <Typography.Text type="secondary">时间列（留空自动识别）</Typography.Text>
              <Select
                className="w-full mt-1"
                allowClear
                showSearch
                placeholder="自动识别"
                value={timeColumn}
                onChange={setTimeColumn}
                options={columnOptions}
              />
            </Col>
            <Col xs={24} md={6}>
              <Typography.Text type="secondary">数值列（留空自动选择）</Typography.Text>
              <Select
                className="w-full mt-1"
                mode="multiple"
                allowClear
                showSearch
                placeholder="自动选择"
                value={valueColumns}
                onChange={setValueColumns}
                options={columnOptions}
              />
            </Col>
            <Col xs={24} md={6}>
              <Typography.Text type="secondary">聚合周期</Typography.Text>
              <Segmented
                className="mt-1"
                value={period}
                onChange={(v) => setPeriod(String(v))}
                options={[
                  { label: "日", value: "day" },
                  { label: "周", value: "week" },
                  { label: "月", value: "month" },
                  { label: "季度", value: "quarter" }
                ]}
              />
            </Col>
            <Col xs={24} md={6} className="flex items-end">
              <Button type="primary" loading={trendMutation.isPending} onClick={() => trendMutation.mutate()}>
                生成趋势
              </Button>
            </Col>
          </Row>

          {trendResult && (
            <div className="mt-4 space-y-3">
              <Alert
                type="info"
                showIcon
                message={`时间列：${trendResult.time_column} · 指标：${trendResult.value_columns.join("、")} · 周期：${trendResult.period}`}
              />
              {buildChartOption(trendResult.chart) && (
                <Card size="small">
                  <ReactECharts option={buildChartOption(trendResult.chart)} style={{ height: 360 }} notMerge />
                </Card>
              )}
              <Table
                size="small"
                bordered
                scroll={{ x: "max-content" }}
                rowKey="period"
                pagination={{ pageSize: 10 }}
                dataSource={trendResult.rows}
                columns={[
                  { title: "周期", dataIndex: "period", fixed: "left" },
                  ...trendResult.value_columns.flatMap((col) => [
                    { title: col, dataIndex: col },
                    {
                      title: `${col} 环比%`,
                      dataIndex: `${col}_mom`,
                      render: (v: number | null) => (v == null ? "-" : <Tag color={v >= 0 ? "green" : "red"}>{v}%</Tag>)
                    },
                    {
                      title: `${col} 同比%`,
                      dataIndex: `${col}_yoy`,
                      render: (v: number | null) => (v == null ? "-" : <Tag color={v >= 0 ? "green" : "red"}>{v}%</Tag>)
                    }
                  ])
                ]}
              />
            </div>
          )}

          <Divider />

          {/* ==================== 智能问答 ==================== */}
          <Typography.Title level={5}>智能问答（自然语言查询）</Typography.Title>
          <Space.Compact style={{ width: "100%" }}>
            <Input data-coach="data-question"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onPressEnter={() => ask(question)}
              placeholder="用中文提问，例如：销售额的最大值 / 各区域的销售额 / 每月销售额趋势"
            />
            <Button
              type="primary"
              icon={<SendOutlined />}
              loading={nlMutation.isPending}
              onClick={() => ask(question)}
            >
              提问
            </Button>
          </Space.Compact>
          <div className="mt-2">
            {SUGGESTED_QUESTIONS.map((q) => (
              <Button key={q} size="small" className="mr-2 mb-1" onClick={() => ask(q)}>
                {q}
              </Button>
            ))}
          </div>

          {nlResult && (
            <div data-coach="data-results" className="mt-4 space-y-3">
              <Alert
                type="success"
                showIcon
                message={
                  <span>
                    <Tag color="blue">{nlResult.intent}</Tag>
                    {nlResult.answer}
                  </span>
                }
              />
              {nlResult.chart && buildChartOption(nlResult.chart) && (
                <Card size="small">
                  <ReactECharts option={buildChartOption(nlResult.chart)} style={{ height: 340 }} notMerge />
                </Card>
              )}
              {nlResult.rows.length > 0 && (
                <Table
                  size="small"
                  bordered
                  scroll={{ x: "max-content" }}
                  rowKey={(_, i) => String(i)}
                  dataSource={nlResult.rows.map((r, i) => ({ ...r, __key: i }))}
                  columns={(nlResult.columns as string[]).map((c) => ({
                    key: c,
                    title: c,
                    dataIndex: c,
                    ellipsis: true
                  }))}
                />
              )}
            </div>
          )}

          <Divider />

          {/* ==================== 洞察报告 ==================== */}
          <Typography.Title level={5}>AI 洞察报告</Typography.Title>
          <Button type="primary" loading={insightMutation.isPending} onClick={() => insightMutation.mutate()}>
            生成洞察报告
          </Button>
          {insightResult && (
            <div className="mt-4">
              <Alert
                type="success"
                showIcon
                message={`报告已生成${insightResult.llm_generated ? "（由 LLM 生成）" : "（当前未配置 LLM，由规则引擎生成；配置 LLM_API_KEY 后将自动润色）"}`}
                className="mb-3"
              />
              <Card size="small">
                <Space direction="vertical" size="middle" className="w-full">
                  {insightResult.report.split("\n").filter(Boolean).map((para, i) => (
                    <Typography.Paragraph key={i} className="!mb-0">
                      {para}
                    </Typography.Paragraph>
                  ))}
                </Space>
              </Card>
            </div>
          )}
        </Card>
      )}

      {!fileId && (
        <Card>
          <Empty description="请先上传 Excel 文件后使用数据分析功能" />
        </Card>
      )}
    </div>
  );
}

/** 简单分隔线组件，避免额外引入 antd Divider 时的重复 import */
function Divider() {
  return <div className="!my-4 border-t border-gray-100" />;
}
