import { apiRequest } from "../lib/api";

export type SystemUser = {
  id: number;
  email: string;
  display_name: string;
  is_active: boolean;
  roles: string[];
  created_at: string | null;
};

export type SystemRole = {
  id: number;
  slug: string;
  name: string;
  description: string;
  permissions: string[];
};

export type SystemPermission = {
  id: number;
  slug: string;
  description: string;
};

export type SystemAuditLog = {
  id: number;
  actor_user_id: number | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  details: Record<string, unknown> | null;
  created_at: string | null;
};

export type SystemUserCreate = {
  email: string;
  display_name: string;
  password: string;
  role_slugs: string[];
  permission_slugs: string[];
  is_active: boolean;
};

export function listUsers(accessToken: string) {
  return apiRequest<SystemUser[]>("/system/users", { accessToken });
}

export function createUser(accessToken: string, payload: SystemUserCreate) {
  return apiRequest<SystemUser>("/system/users", {
    accessToken,
    body: payload,
    method: "POST",
  });
}

export function listRoles(accessToken: string) {
  return apiRequest<SystemRole[]>("/system/roles", { accessToken });
}

export function listPermissions(accessToken: string) {
  return apiRequest<SystemPermission[]>("/system/permissions", { accessToken });
}

export function listAuditLogs(accessToken: string, limit = 50) {
  return apiRequest<SystemAuditLog[]>(`/system/audit-logs?limit=${limit}`, { accessToken });
}
