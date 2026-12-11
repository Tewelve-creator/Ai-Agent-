// 数据分析模块 API 封装（王瑞负责，第二阶段 AI 能力）
// 统一返回格式: { code: 0, message: "ok", data: {...} }
import { api } from "./api";

/** 清洗结果 */
export interface CleanResult {
  sheet: string;
  /** 清洗前后对比报告 */
  report: {
    missing: { strategy: string; before: number; after: number; filled_cells: number };
    outlier: { strategy: string; detected_count: number; columns: string[] };
  };
  /** 清洗后数据预览 */
  preview: {
    total: number;
    limit: number;
    columns: { key: string; title: string }[];
    rows: Record<string, unknown>[];
  };
  /** 异常值行（row_index 从 1 开始） */
  outlier_rows: { row_index: number; values: Record<string, unknown> }[];
}

/** 趋势分析结果 */
export interface TrendResult {
  sheet: string;
  time_column: string;
  value_columns: string[];
  period: string;
  agg: string;
  rows: Record<string, unknown>[];
  chart: { chart_type: string; x_column: string; x_data: (string | number | null)[]; series: { name: string; data: (number | null)[] }[] };
  summary: Record<string, { latest: number; previous: number; mom: number | null }>;
}

/** 自然语言查询结果 */
export interface NlQueryResult {
  sheet: string;
  question: string;
  intent: string;
  answer: string;
  result: Record<string, unknown>;
  columns: { key: string; title: string }[] | string[];
  rows: Record<string, unknown>[];
  chart: { chart_type: string; x_column: string; x_data: (string | number | null)[]; series: { name: string; data: (number | null)[] }[] } | null;
}

/** 洞察报告结果 */
export interface InsightResult {
  sheet: string;
  report: string;
  sections: string[];
  llm_generated: boolean;
  facts: Record<string, unknown>;
}

/** 数据清洗 */
export async function cleanData(params: {
  file_id: string;
  sheet?: string;
  missing_strategy?: "none" | "fill_mean" | "fill_median" | "fill_constant" | "drop_rows";
  missing_columns?: string[];
  fill_value?: number | string;
  outlier_strategy?: "none" | "zscore" | "iqr";
  outlier_columns?: string[];
  outlier_threshold?: number;
}): Promise<CleanResult> {
  const res = await api.post("/data/clean", params);
  return res.data.data;
}

/** 趋势分析（周期聚合 + 环比 + 同比） */
export async function trendAnalysis(params: {
  file_id: string;
  sheet?: string;
  time_column?: string;
  value_columns?: string[];
  period?: "day" | "week" | "month" | "quarter";
  agg?: "sum" | "mean";
}): Promise<TrendResult> {
  const res = await api.post("/data/trend", params);
  return res.data.data;
}

/** 自然语言查询 */
export async function nlQuery(params: {
  file_id: string;
  sheet?: string;
  question: string;
}): Promise<NlQueryResult> {
  const res = await api.post("/data/nl-query", params);
  return res.data.data;
}

/** AI 洞察报告 */
export async function generateInsight(params: {
  file_id: string;
  sheet?: string;
}): Promise<InsightResult> {
  const res = await api.post("/data/insight", params);
  return res.data.data;
}
