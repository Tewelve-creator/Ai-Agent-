import { api } from "./api";
import type { ApiResponse, OAFlow, OAListData, OAListQuery } from "../types/oa";
import type { TaskResult } from "../types/task";

export async function fetchOAFlows(params: OAListQuery = {}) {
  const { data } = await api.get<ApiResponse<OAListData>>("/oa", { params });
  return data.data;
}

export async function fetchOADetail(id: number, accountEmail?: string) {
  const { data } = await api.get<ApiResponse<OAFlow>>(`/oa/${id}`, {
    params: accountEmail ? { account_email: accountEmail } : undefined
  });
  return data.data;
}

export async function createOAFlow(payload: Record<string, unknown>) {
  const { data } = await api.post<ApiResponse<OAFlow>>("/oa", payload);
  return data.data;
}

export async function actOAFlow(
  id: number,
  payload: {
    action: "approve" | "reject" | "transfer";
    comment?: string;
    transfer_to?: string;
  },
  accountEmail?: string
) {
  const { data } = await api.post<ApiResponse<OAFlow>>(`/oa/${id}/action`, payload, {
    params: accountEmail ? { account_email: accountEmail } : undefined
  });
  return data.data;
}

export async function deleteOAFlow(id: number, accountEmail?: string) {
  const { data } = await api.delete<ApiResponse<{ id: number }>>(`/oa/${id}`, {
    params: accountEmail ? { account_email: accountEmail } : undefined
  });
  return data.data;
}

export async function suggestOAApproval(id: number, accountEmail?: string) {
  const { data } = await api.post<TaskResult>(
    `/oa/${id}/ai-suggest`,
    {},
    {
      timeout: 120000,
      params: accountEmail ? { account_email: accountEmail } : undefined
    }
  );
  return data;
}
