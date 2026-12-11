import { api } from "./api";

export type OrgDepartment = {
  id: string;
  name: string;
  code: string;
  enabled: boolean;
  created_at?: string | null;
};

export type OrgMember = {
  id: string;
  department_id: string;
  phone?: string;
  phone_tail: string;
  owner_id: string;
  is_manager: boolean;
  created_at?: string | null;
};

export type MeDepartment = {
  department: OrgDepartment | null;
  membership: OrgMember | null;
  members: OrgMember[];
  hint?: string | null;
};

export async function fetchDepartments(): Promise<OrgDepartment[]> {
  const res = await api.get("/org/departments");
  return (res.data?.data ?? []) as OrgDepartment[];
}

export async function createDepartment(body: {
  name: string;
  code: string;
  enabled?: boolean;
}): Promise<OrgDepartment> {
  const res = await api.post("/org/departments", body);
  return res.data?.data as OrgDepartment;
}

export async function updateDepartment(
  id: string,
  body: { name?: string; code?: string; enabled?: boolean }
): Promise<OrgDepartment> {
  const res = await api.patch(`/org/departments/${id}`, body);
  return res.data?.data as OrgDepartment;
}

export async function fetchDepartmentMembers(id: string): Promise<OrgMember[]> {
  const res = await api.get(`/org/departments/${id}/members`);
  return (res.data?.data ?? []) as OrgMember[];
}

export async function replaceDepartmentMembers(
  id: string,
  members: { phone: string; is_manager?: boolean }[],
  opts?: { confirm_empty?: boolean }
): Promise<{
  members: OrgMember[];
  role_sync_warnings: { phone: string; code: string; message: string }[];
  role_sync_applied: number;
}> {
  const res = await api.put(`/org/departments/${id}/members`, {
    members,
    confirm_empty: !!opts?.confirm_empty
  });
  const data = res.data?.data;
  if (Array.isArray(data)) {
    return { members: data as OrgMember[], role_sync_warnings: [], role_sync_applied: 0 };
  }
  return {
    members: (data?.members ?? []) as OrgMember[],
    role_sync_warnings: (data?.role_sync_warnings ?? []) as {
      phone: string;
      code: string;
      message: string;
    }[],
    role_sync_applied: Number(data?.role_sync_applied || 0)
  };
}

export async function fetchMyDepartment(): Promise<MeDepartment> {
  const res = await api.get("/org/me/department");
  return (res.data?.data ?? {}) as MeDepartment;
}
