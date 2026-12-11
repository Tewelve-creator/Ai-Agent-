// Excel 模块 API 封装（王瑞负责）
// 统一返回格式: { code: 0, message: "ok", data: {...} }
import { api } from "./api";

/** 后端统一返回包装 */
export interface ApiEnvelope<T> {
  code: number;
  message: string;
  data: T;
}

/** 上传结果 */
export interface UploadResult {
  file_id: string;
  filename: string;
  size: number;
  /** 实际存储位置: minio（已同步 MinIO）| local（仅本地） */
  stored: "minio" | "local";
  sheet_names: string[];
  active_sheet: string | null;
}

/** 数据预览结果 */
export interface PreviewResult {
  sheet: string;
  total: number;
  page: number;
  page_size: number;
  columns: { key: string; title: string }[];
  rows: Record<string, unknown>[];
}

/** 单列统计 */
export interface ColumnStat {
  name: string;
  dtype: string;
  missing: number;
  missing_rate: number;
  unique_count: number;
  numeric?: { min: number | null; max: number | null; mean: number | null; median: number | null; std: number | null };
  top_value?: unknown;
  top_count?: number;
}

/** 统计结果 */
export interface StatsResult {
  sheet: string;
  row_count: number;
  col_count: number;
  missing_total: number;
  missing_rate: number;
  columns: ColumnStat[];
}

/** 图表数据（ECharts 格式） */
export interface ChartResult {
  sheet: string;
  chart_type: "bar" | "line";
  x_column: string;
  x_data: (string | number | null)[];
  series: { name: string; data: (number | null)[] }[];
  limit: number;
}

/** AI 生成表格结果 */
export interface GenerateExcelResult {
  file_id: string;
  filename: string;
  size: number;
  stored: "minio" | "local";
  sheet_names: string[];
  active_sheet: string;
  columns: string[];
  row_count: number;
  preview_rows: Record<string, unknown>[];
  notes: string;
  llm_generated: boolean;
  llm_error?: string | null;
  download_path: string;
}

/** 按需求 AI 生成 Excel */
export async function generateExcel(params: {
  prompt: string;
  rows?: number;
  with_sample_data?: boolean;
}): Promise<GenerateExcelResult> {
  const res = await api.post<ApiEnvelope<GenerateExcelResult>>("/excel/generate", {
    prompt: params.prompt,
    rows: params.rows ?? 8,
    with_sample_data: params.with_sample_data ?? true
  });
  return res.data.data;
}

/** 下载已生成/已上传的 Excel */
export async function downloadExcel(fileId: string, filename?: string): Promise<void> {
  const res = await api.get("/excel/download", {
    params: { file_id: fileId },
    responseType: "blob"
  });
  const blob = new Blob([res.data], {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || `${fileId}.xlsx`;
  a.click();
  URL.revokeObjectURL(url);
}

/** 上传文件，onProgress 回调上传进度百分比 */
export async function uploadExcel(file: File, onProgress?: (percent: number) => void): Promise<UploadResult> {
  const form = new FormData();
  form.append("file", file);
  const res = await api.post<ApiEnvelope<UploadResult>>("/excel/upload", form, {
    onUploadProgress: (e) => {
      if (e.total) onProgress?.(Math.round((e.loaded / e.total) * 100));
    }
  });
  return res.data.data;
}

/** 获取 Sheet 列表 */
export async function fetchSheets(fileId: string): Promise<string[]> {
  const res = await api.get<ApiEnvelope<{ sheet_names: string[] }>>("/excel/sheets", {
    params: { file_id: fileId }
  });
  return res.data.data.sheet_names;
}

/** 分页预览 + 排序 */
export async function fetchPreview(params: {
  file_id: string;
  sheet?: string;
  page?: number;
  page_size?: number;
  sort_by?: string;
  sort_order?: "asc" | "desc";
}): Promise<PreviewResult> {
  const res = await api.get<ApiEnvelope<PreviewResult>>("/excel/preview", { params });
  return res.data.data;
}

/** 基础统计 */
export async function fetchStats(fileId: string, sheet?: string): Promise<StatsResult> {
  const res = await api.get<ApiEnvelope<StatsResult>>("/excel/stats", {
    params: { file_id: fileId, sheet }
  });
  return res.data.data;
}

/** 图表数据 */
export async function fetchChart(params: {
  file_id: string;
  sheet?: string;
  chart_type?: "bar" | "line";
  x_column?: string;
  y_columns?: string[];
  limit?: number;
}): Promise<ChartResult> {
  const res = await api.get<ApiEnvelope<ChartResult>>("/excel/chart", {
    params: { ...params, y_columns: params.y_columns?.join(",") }
  });
  return res.data.data;
}
