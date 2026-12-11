import { api } from "./api";

export type VizKpi = { key: string; label: string; value: number; unit: string };

export type VizWidget = {
  id: string;
  type: string;
  title: string;
  span: number;
  chart_type?: string;
};

export type VizDashboard = {
  id: string;
  name: string;
  widgets: VizWidget[];
  created_at: number;
  updated_at: number;
};

export type VizOverview = {
  days: number;
  kpis: VizKpi[];
  activity_trend: Array<{ date: string; messages: number; tasks?: number }>;
  module_usage: Array<{ name: string; value: number }>;
  rag_progress: Array<{ name: string; value: number }>;
  rag_stats: Record<string, unknown>;
  browser_stats: { search_count: number; fetch_count: number; research_count: number };
  task_completion_rate: number;
  default_widgets?: VizWidget[];
};

export type VizDataSource = { id: string; name: string; path: string };

export async function fetchVizOverview(days = 7) {
  const { data } = await api.get("/viz/overview", { params: { days } });
  return data.data as VizOverview;
}

export async function fetchVizSources() {
  const { data } = await api.get("/viz/sources");
  return data.data as VizDataSource[];
}

export async function fetchDashboards() {
  const { data } = await api.get("/viz/dashboards");
  return data.data as VizDashboard[];
}

export async function createDashboard(name: string, widgets?: VizWidget[]) {
  const { data } = await api.post("/viz/dashboards", { name, widgets });
  return data.data as VizDashboard;
}

export async function updateDashboard(id: string, patch: { name?: string; widgets?: VizWidget[] }) {
  const { data } = await api.patch(`/viz/dashboards/${id}`, patch);
  return data.data as VizDashboard;
}

export async function deleteDashboard(id: string) {
  await api.delete(`/viz/dashboards/${id}`);
}
