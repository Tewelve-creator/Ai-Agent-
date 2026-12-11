import { api } from "./api";

export type ConnectorStatus = "connected" | "unconfigured" | "error";

export type Connector = {
  id: string;
  name: string;
  category: string;
  description: string;
  icon: string;
  status: ConnectorStatus;
  message: string;
  detail?: Record<string, unknown>;
  env_keys?: string[];
  setup_guide?: string[];
  checked_at: number;
};

export type TestLog = {
  id: string;
  name: string;
  status: ConnectorStatus;
  message: string;
  latency_ms: number;
  checked_at: number;
};

export type IntegrationOverview = {
  summary: {
    total: number;
    connected: number;
    unconfigured: number;
    error: number;
    app_env: string;
    health_score?: number;
  };
  items: Connector[];
  env_hints: Record<string, string>;
  recent_logs?: TestLog[];
};

export type ConnectorTestResult = TestLog & { detail?: Record<string, unknown> };

export async function fetchIntegrations() {
  const { data } = await api.get("/integration");
  return data.data as IntegrationOverview;
}

export async function fetchConnector(id: string) {
  const { data } = await api.get(`/integration/${id}`);
  return data.data as Connector & { recent_logs?: TestLog[] };
}

export async function fetchIntegrationLogs(limit = 20) {
  const { data } = await api.get("/integration/logs", { params: { limit } });
  return data.data as TestLog[];
}

export async function testConnector(id: string) {
  const { data } = await api.post(`/integration/${id}/test`);
  return data.data as ConnectorTestResult;
}

export async function testAllConnectors() {
  const { data } = await api.post("/integration/test-all");
  return data.data as { results: ConnectorTestResult[]; passed: number; total: number };
}
