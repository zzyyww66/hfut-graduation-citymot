import { apiRequest } from "../lib/api";

import { parseSessionPayload, type LoginCredentials, type SessionPayload } from "./types";

export async function loginSession(
  credentials: LoginCredentials,
): Promise<SessionPayload> {
  const payload = await apiRequest<unknown>("/auth/login", {
    method: "POST",
    body: credentials,
  });

  return parseSessionPayload(payload);
}

export async function getCurrentSession(
  accessToken: string,
): Promise<SessionPayload> {
  const payload = await apiRequest<unknown>("/auth/me", {
    accessToken,
  });

  return parseSessionPayload(payload);
}
