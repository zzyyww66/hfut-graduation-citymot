import { parseSessionPayload, type SessionPayload } from "./types";

export const SESSION_STORAGE_KEY = "citymot.auth.session";

export function readStoredSession(): SessionPayload | null {
  if (typeof window === "undefined") {
    return null;
  }

  const rawValue = window.localStorage.getItem(SESSION_STORAGE_KEY);
  if (rawValue === null) {
    return null;
  }

  try {
    return parseSessionPayload(JSON.parse(rawValue));
  } catch {
    window.localStorage.removeItem(SESSION_STORAGE_KEY);
    return null;
  }
}

export function persistSession(session: SessionPayload): void {
  if (typeof window === "undefined") {
    return;
  }

  window.localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));
}

export function clearStoredSession(): void {
  if (typeof window === "undefined") {
    return;
  }

  window.localStorage.removeItem(SESSION_STORAGE_KEY);
}
