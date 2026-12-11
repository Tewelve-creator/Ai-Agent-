import { api } from "./api";

export type SystemSettings = {
  app: { name: string; env: string; frontend_origin: string; api_prefix: string };
  llm: {
    provider: string;
    model: string;
    base_url: string;
    api_key_configured: boolean;
    api_key_hint: string;
    embedding_model: string;
    max_context_chars: number;
  };
  storage: {
    database_configured: boolean;
    redis_configured: boolean;
    minio_endpoint: string;
    minio_bucket: string;
    minio_configured: boolean;
  };
  features: {
    browser_use_playwright: boolean;
    auth_demo_echo_code: boolean;
    smtp_configured: boolean;
    sms_configured?: boolean;
    overrides?: Record<string, boolean>;
    runtime_editable?: string[];
  };
  smtp: { host: string; port: number; from: string; user_hint: string };
};

export type UserSettings = {
  theme: string;
  locale: string;
  default_module: string;
  email_notifications: boolean;
  compact_sidebar: boolean;
  dashboard_refresh_seconds: number;
};

export type FeaturePatch = {
  browser_use_playwright?: boolean;
  auth_demo_echo_code?: boolean;
};

export async function fetchSystemSettings() {
  const { data } = await api.get("/settings");
  return data.data as SystemSettings;
}

export async function reloadSystemSettings() {
  const { data } = await api.post("/settings/reload");
  return data.data as SystemSettings;
}

export async function updateRuntimeFeatures(patch: FeaturePatch) {
  const { data } = await api.patch("/settings/features", patch);
  return data.data as SystemSettings;
}

export async function fetchUserSettings() {
  const { data } = await api.get("/settings/user");
  return data.data as UserSettings;
}

export async function updateUserSettings(patch: Partial<UserSettings>) {
  const { data } = await api.patch("/settings/user", patch);
  return data.data as UserSettings;
}
