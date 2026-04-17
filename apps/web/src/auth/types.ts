export const APP_SECTION_KEYS = [
  "overview",
  "realtime",
  "history",
  "events",
  "statistics",
  "devices",
  "system",
] as const;

export type AppSectionKey = (typeof APP_SECTION_KEYS)[number];

export type SessionUser = {
  id: number;
  email: string;
  display_name: string;
  roles: string[];
};

export type SessionPayload = {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: SessionUser;
  permissions: string[];
  sections: AppSectionKey[];
};

export type LoginCredentials = {
  email: string;
  password: string;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

function isSectionArray(value: unknown): value is AppSectionKey[] {
  return (
    Array.isArray(value) &&
    value.every(
      (item) =>
        typeof item === "string" &&
        APP_SECTION_KEYS.includes(item as AppSectionKey),
    )
  );
}

export function parseSessionPayload(value: unknown): SessionPayload {
  if (!isRecord(value)) {
    throw new Error("Invalid session payload.");
  }

  const { access_token, token_type, expires_in, user, permissions, sections } =
    value;

  if (typeof access_token !== "string" || access_token.length === 0) {
    throw new Error("Invalid session payload.");
  }

  if (typeof token_type !== "string" || token_type.length === 0) {
    throw new Error("Invalid session payload.");
  }

  if (typeof expires_in !== "number" || !Number.isFinite(expires_in)) {
    throw new Error("Invalid session payload.");
  }

  if (!isRecord(user)) {
    throw new Error("Invalid session payload.");
  }

  const { id, email, display_name, roles } = user;

  if (typeof id !== "number" || !Number.isFinite(id)) {
    throw new Error("Invalid session payload.");
  }

  if (typeof email !== "string" || email.length === 0) {
    throw new Error("Invalid session payload.");
  }

  if (typeof display_name !== "string" || display_name.length === 0) {
    throw new Error("Invalid session payload.");
  }

  if (!isStringArray(roles) || !isStringArray(permissions) || !isSectionArray(sections)) {
    throw new Error("Invalid session payload.");
  }

  return {
    access_token,
    token_type,
    expires_in,
    user: {
      id,
      email,
      display_name,
      roles,
    },
    permissions,
    sections,
  };
}
