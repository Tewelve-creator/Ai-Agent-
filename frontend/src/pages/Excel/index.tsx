// Excel Agent 数据分析页面（王瑞负责）
// 功能：AI 生成表格 / 文件上传 → Sheet 选择 → 基础统计 → 数据预览 → ECharts 图表
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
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
  Statistic,
  Switch,
  Table,
  Typography,
  Upload
} from "antd";
import type { TableProps } from "antd";
import { DownloadOutlined, InboxOutlined, ReloadOutlined, ThunderboltOutlined } from "@ant-design/icons";
import ReactECharts from "echarts-for-react";
import type { ColumnStat } from "../../services/excel";
import {
  downloadExcel,
  fetchChart,
  fetchPreview,
  fetchSheets,
  fetchStats,
  generateExcel,
  uploadExcel
} from "../../services/excel";
import { useExcelStore } from "../../stores/excel";

const { Dragger } = Upload;
const { TextArea } = Input;

const GENERATE_PRESETS = [
  "做一张差旅报销明细表，含日期、部门、事由、交通费、住宿费、合计",
  "生成员工花名册：工号、姓名、部门、岗位、入职日期、状态",
  "创建本月销售订单表，字段含客户、产品、数量、单价、金额、下单日期",
  "做一份库存盘点表，含物料编码、名称、规格、库存数量、安全库存"
];

export default function ExcelPage() {
  const { message } = AntdApp.useApp();
  const [searchParams] = useSearchParams();
  const { fileId, fileName, sheetNames, activeSheet, setFile, setActiveSheet, reset } = useExcelStore();

  const [entryMode, setEntryMode] = useState<"generate" | "upload">("generate");
  const [prompt, setPrompt] = useState("");
  const [genRows, setGenRows] = useState(8);
  const [withSample, setWithSample] = useState(true);
  const [genNotes, setGenNotes] = useState("");

  const [uploading, setUploading] = useState(false);
  const [uploadPercent, setUploadPercent] = useState(0);

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [sortBy, setSortBy] = useState<string | undefined>();
  const [sortOrder, setSortOrder] = useState<"asc" | "desc" | undefined>();

  const [chartType, setChartType] = useState<"bar" | "line">("bar");
  const [xColumn, setXColumn] = useState<string | undefined>();
  const [yColumns, setYColumns] = useState<string[]>([]);

  const generateMut = useMutation({
    mutationFn: () =>
      generateExcel({
        prompt: prompt.trim(),
        rows: genRows,
        with_sample_data: withSample
      }),
    onSuccess: (data) => {
      setPage(1);
      setSortBy(undefined);
      setSortOrder(undefined);
      setXColumn(undefined);
      setYColumns([]);
      setFile(data.file_id, data.filename, data.sheet_names, data.active_sheet);
      setGenNotes(data.notes || "");
      message.success(
        data.llm_generated
          ? `已用 AI 生成「${data.filename}」`
          : `已生成「${data.filename}」（规则模板${data.llm_error ? `：${data.llm_error}` : ""}）`
      );
    },
    onError: (e) => {
      const err = e as { response?: { data?: { detail?: string } }; message?: string };
      message.error(err.response?.data?.detail || err.message || "生成失败");
    }
  });

  const handleUpload = async (file: File) => {
    setUploading(true);
    setUploadPercent(0);
    try {
      const result = await uploadExcel(file, setUploadPercent);
      setPage(1);
      setSortBy(undefined);
      setSortOrder(undefined);
      setXColumn(undefined);
      setYColumns([]);
      setGenNotes("");
      setFile(result.file_id, result.filename, result.sheet_names, result.active_sheet ?? undefined);
      message.success(`上传成功：${result.filename}`);
    } catch (e) {
      const err = e as { message?: string };
      const detail = err?.message ?? "";
      message.error(
        detail.includes("timeout")
          ? "上传超时，请稍后重试"
          : "上传失败，请检查文件格式（支持 .xlsx / .csv）"
      );
    } finally {
      setUploading(false);
    }
  };

  useEffect(() => {
    const from = searchParams.get("from");
    const fid = (searchParams.get("file_id") || "").trim();
    if (from !== "multi-agent" || !fid || fileId === fid) return;
    void fetchSheets(fid)
      .then((names) => {
        setFile(fid, `协同文件_${fid.slice(0, 8)}`, names, names[0]);
        message.info("已加载多 Agent 协同中的 Excel 文件");
      })
      .catch(() => message.warning("无法加载 file_id，请确认文件仍存在"));
  }, [fileId, message, searchParams, setFile]);

  const statsQuery = useQuery({
    queryKey: ["excel-stats", fileId, activeSheet],
    queryFn: () => fetchStats(fileId!, activeSheet),
    enabled: !!fileId && !!activeSheet
  });

  const previewQuery = useQuery({
    queryKey: ["excel-preview", fileId, activeSheet, page, pageSize, sortBy, sortOrder],
    queryFn: () =>
      fetchPreview({
        file_id: fileId!,
        sheet: activeSheet,
        page,
        page_size: pageSize,
        sort_by: sortBy,
        sort_order: sortOrder
      }),
    enabled: !!fileId && !!activeSheet
  });

  const chartColumns = previewQuery.data?.columns ?? [];
  const effectiveX = xColumn ?? chartColumns[0]?.key;
  const effectiveY =
    yColumns.length > 0
      ? yColumns
      : ([chartColumns[1]?.key ?? chartColumns[0]?.key].filter(Boolean) as string[]);

  const chartQuery = useQuery({
    queryKey: ["excel-chart", fileId, activeSheet, chartType, effectiveX, effectiveY],
    queryFn: () =>
      fetchChart({
        file_id: fileId!,
        sheet: activeSheet,
        chart_type: chartType,
        x_column: effectiveX,
        y_columns: effectiveY
      }),
    enabled: !!fileId && !!activeSheet && !!effectiveX && effectiveY.length > 0
  });

  const stats = statsQuery.data;
  const preview = previewQuery.data;

  const tableColumns: TableProps<Record<string, unknown>>["columns"] = useMemo(
    () =>
      (preview?.columns ?? []).map((col) => ({
        key: col.key,
        title: col.title,
        dataIndex: col.key,
        sorter: true,
        ellipsis: true
      })),
    [preview]
  );

  const handleTableChange: TableProps<Record<string, unknown>>["onChange"] = (
    pagination,
    _filters,
    sorter
  ) => {
    setPage(pagination.current ?? 1);
    setPageSize(pagination.pageSize ?? 10);
    const current = Array.isArray(sorter) ? sorter[0] : sorter;
    if (current && current.order && current.field != null) {
      setSortBy(String(current.field));
      setSortOrder(current.order === "ascend" ? "asc" : "desc");
    } else {
      setSortBy(undefined);
      setSortOrder(undefined);
    }
  };

  const columnStatsDataSource = (stats?.columns ?? []).map((c) => ({ ...c, key: c.name }));

  const chartOption = useMemo(() => {
    const data = chartQuery.data;
    return {
      tooltip: { trigger: "axis" },
      legend: { top: 0 },
      grid: { left: 56, right: 24, top: 48, bottom: 48 },
      xAxis: {
        type: "category",
        name: data?.x_column,
        data: data?.x_data ?? [],
        axisLabel: { interval: 0, rotate: 30 }
      },
      yAxis: { type: "value" },
      series: (data?.series ?? []).map((s) => ({
        name: s.name,
        type: data?.chart_type ?? "bar",
        data: s.data,
        smooth: true
      }))
    };
  }, [chartQuery.data]);

  const chartSeries = chartQuery.data?.series ?? [];
  const hasChartValues = chartSeries.some((s) => s.data.some((v) => v !== null && v !== undefined));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Typography.Title level={2} className="!mb-1">
            Excel Agent
          </Typography.Title>
          <Typography.Paragraph type="secondary" className="!mb-0">
            可用自然语言生成表格，或上传现有 Excel 做统计与图表分析
          </Typography.Paragraph>
        </div>
        <Segmented
          value={entryMode}
          onChange={(v) => setEntryMode(v as "generate" | "upload")}
          options={[
            { label: "AI 生成表格", value: "generate" },
            { label: "上传文件", value: "upload" }
          ]}
        />
      </div>

      {entryMode === "generate" ? (
        <Card title="AI 生成表格" className="!rounded-xl">
          <Space direction="vertical" className="w-full" size="middle">
            <TextArea
              rows={4}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="描述你要的表格，例如：做一张差旅报销明细表，包含日期、部门、事由、费用项…"
              maxLength={2000}
              showCount
            />
            <div className="flex flex-wrap gap-2">
              {GENERATE_PRESETS.map((p) => (
                <Button key={p} size="small" type="dashed" onClick={() => setPrompt(p)}>
                  {p.slice(0, 18)}…
                </Button>
              ))}
            </div>
            <Space wrap>
              <span>示例行数</span>
              <Select
                style={{ width: 100 }}
                value={genRows}
                onChange={setGenRows}
                options={[5, 8, 10, 15, 20].map((n) => ({ label: `${n} 行`, value: n }))}
              />
              <span>填充示例数据</span>
              <Switch checked={withSample} onChange={setWithSample} />
              <Button
                type="primary"
                icon={<ThunderboltOutlined />}
                loading={generateMut.isPending}
                onClick={() => {
                  if (prompt.trim().length < 4) {
                    message.warning("请描述更具体的表格需求");
                    return;
                  }
                  generateMut.mutate();
                }}
              >
                生成 Excel
              </Button>
            </Space>
            {genNotes ? <Alert type="info" showIcon message="设计说明" description={genNotes} /> : null}
          </Space>
        </Card>
      ) : (
        <Card data-coach="excel-upload" title="上传 Excel 文件">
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
                description={`file_id：${fileId}　·　Sheet 数量：${sheetNames.length}`}
                action={
                  <Button size="small" icon={<ReloadOutlined />} onClick={reset}>
                    重新上传
                  </Button>
                }
              />
              {uploading && <Progress percent={uploadPercent} />}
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
      )}

      {fileId && (
        <>
          <Card
            size="small"
            className="!rounded-xl"
            title={`当前工作簿：${fileName}`}
            extra={
              <Space>
                <Button
                  size="small"
                  icon={<DownloadOutlined />}
                  onClick={() =>
                    downloadExcel(fileId, fileName || undefined).catch(() => message.error("下载失败"))
                  }
                >
                  下载
                </Button>
                <Button
                  size="small"
                  onClick={() => {
                    reset();
                    setGenNotes("");
                  }}
                >
                  清空
                </Button>
              </Space>
            }
          >
            <Typography.Text type="secondary">
              file_id：{fileId} · Sheet：{sheetNames.join(" / ") || "-"}
            </Typography.Text>
          </Card>

          <Card data-coach="excel-stats"
            title="Sheet 与基础统计"
            extra={
              <Select
                style={{ width: 260 }}
                placeholder="选择要分析的 Sheet"
                value={activeSheet}
                options={sheetNames.map((name) => ({ label: name, value: name }))}
                onChange={(value) => setActiveSheet(value)}
              />
            }
          >
            <Spin spinning={statsQuery.isFetching}>
              <Row gutter={16} className="mb-4">
                <Col span={6}>
                  <Card size="small">
                    <Statistic title="数据行数" value={stats?.row_count ?? "-"} />
                  </Card>
                </Col>
                <Col span={6}>
                  <Card size="small">
                    <Statistic title="数据列数" value={stats?.col_count ?? "-"} />
                  </Card>
                </Col>
                <Col span={6}>
                  <Card size="small">
                    <Statistic title="空值总数" value={stats?.missing_total ?? "-"} />
                  </Card>
                </Col>
                <Col span={6}>
                  <Card size="small">
                    <Statistic
                      title="整体空值率"
                      value={stats ? (stats.missing_rate * 100).toFixed(2) : "-"}
                      suffix="%"
                    />
                  </Card>
                </Col>
              </Row>

              <Table
                size="small"
                bordered
                pagination={false}
                dataSource={columnStatsDataSource}
                scroll={{ x: "max-content" }}
                columns={[
                  { title: "列名", dataIndex: "name", key: "name", width: 160 },
                  { title: "类型", dataIndex: "dtype", key: "dtype", width: 110 },
                  { title: "空值数", dataIndex: "missing", key: "missing", width: 90 },
                  {
                    title: "空值率",
                    dataIndex: "missing_rate",
                    key: "missing_rate",
                    width: 100,
                    render: (rate: number) => `${(rate * 100).toFixed(2)}%`
                  },
                  { title: "唯一值数", dataIndex: "unique_count", key: "unique_count", width: 100 },
                  {
                    title: "统计信息",
                    key: "summary",
                    render: (_, record: ColumnStat) =>
                      record.numeric
                        ? `范围 ${record.numeric.min} ~ ${record.numeric.max}，均值 ${record.numeric.mean}`
                        : record.top_value != null
                          ? `TOP：${String(record.top_value)}（${record.top_count} 次）`
                          : "-"
                  }
                ]}
              />
            </Spin>
          </Card>

          <Card data-coach="excel-preview" title="数据预览">
            <Table
              rowKey={(_, index) => String(index)}
              loading={previewQuery.isFetching}
              size="small"
              bordered
              dataSource={preview?.rows ?? []}
              columns={tableColumns}
              onChange={handleTableChange}
              scroll={{ x: "max-content" }}
              pagination={{
                current: page,
                pageSize,
                total: preview?.total ?? 0,
                showSizeChanger: true,
                pageSizeOptions: [10, 20, 50, 100],
                showTotal: (total) => `共 ${total} 行`
              }}
            />
          </Card>

          <Card
            title="图表分析"
            extra={
              <Space>
                <Segmented
                  value={chartType}
                  onChange={(value) => setChartType(value as "bar" | "line")}
                  options={[
                    { label: "柱状图", value: "bar" },
                    { label: "折线图", value: "line" }
                  ]}
                />
                <Select
                  style={{ width: 200 }}
                  placeholder="X 轴（类别）"
                  value={effectiveX}
                  options={chartColumns.map((c) => ({ label: c.title, value: c.key }))}
                  onChange={(value) => setXColumn(value)}
                />
                <Select
                  style={{ width: 240 }}
                  mode="multiple"
                  maxCount={4}
                  placeholder="Y 轴（数值，可多选）"
                  value={yColumns.length > 0 ? yColumns : undefined}
                  options={chartColumns
                    .filter((c) => c.key !== effectiveX)
                    .map((c) => ({ label: c.title, value: c.key }))}
                  onChange={(values) => setYColumns(values)}
                />
              </Space>
            }
          >
            {chartQuery.isLoading ? (
              <div className="flex justify-center py-16">
                <Spin />
              </div>
            ) : chartSeries.length > 0 && hasChartValues ? (
              <ReactECharts option={chartOption} style={{ height: 420 }} notMerge />
            ) : chartSeries.length > 0 ? (
              <Empty description="所选 Y 轴列没有数值数据，请在上方选择数值列（如销售额、订单数）" />
            ) : (
              <Empty description="暂无图表数据，请选择 X / Y 轴列" />
            )}
          </Card>
        </>
      )}
    </div>
  );
}
