export const RUNTIME_CONFIG_PATH = "/citymot-runtime.json";

type RuntimeConfig = {
  app_name: string;
  api_prefix: string;
  api_base_url: string;
};

type ApiRequestOptions = {
  method?: string;
  body?: unknown;
  accessToken?: string;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  timeoutMs?: number;
};

type ApiFetchOptions = {
  accessToken?: string;
  headers?: Record<string, string>;
  method?: string;
  signal?: AbortSignal;
  timeoutMs?: number;
};

type ErrorPayload = {
  detail?: string;
};

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

let runtimeConfigPromise: Promise<RuntimeConfig> | null = null;
const DEFAULT_API_REQUEST_TIMEOUT_MS = 30_000;

function isRuntimeConfig(value: unknown): value is RuntimeConfig {
  if (typeof value !== "object" || value === null) {
    return false;
  }

  const candidate = value as Partial<RuntimeConfig>;
  return (
    typeof candidate.app_name === "string" &&
    typeof candidate.api_prefix === "string" &&
    typeof candidate.api_base_url === "string"
  );
}

function parseJsonBody(rawBody: string): unknown {
  return rawBody.length === 0 ? null : (JSON.parse(rawBody) as unknown);
}

async function loadRuntimeConfig(): Promise<RuntimeConfig> {
  const response = await fetchWithTimeout(RUNTIME_CONFIG_PATH, {
    headers: {
      Accept: "application/json",
    },
  });

  const rawBody = await response.text();
  const parsedBody = parseJsonBody(rawBody);

  if (!response.ok) {
    const detail =
      typeof (parsedBody as ErrorPayload | null)?.detail === "string"
        ? (parsedBody as ErrorPayload).detail!
        : response.statusText || "Request failed";

    throw new ApiError(response.status, detail);
  }

  if (!isRuntimeConfig(parsedBody)) {
    throw new Error("Invalid runtime config payload.");
  }

  return parsedBody;
}

async function getRuntimeConfig(): Promise<RuntimeConfig> {
  if (runtimeConfigPromise === null) {
    runtimeConfigPromise = loadRuntimeConfig().catch((error: unknown) => {
      runtimeConfigPromise = null;
      throw error;
    });
  }

  return runtimeConfigPromise;
}

function joinApiBaseUrl(baseUrl: string, path: string): string {
  const normalizedBaseUrl = baseUrl.endsWith("/")
    ? baseUrl.slice(0, -1)
    : baseUrl;
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;

  return `${normalizedBaseUrl}${normalizedPath}`;
}

export async function resolveRuntimeUrl(path: string): Promise<string> {
  if (path.startsWith("http://") || path.startsWith("https://")) {
    return path;
  }

  const runtimeConfig = await getRuntimeConfig();

  if (path.startsWith("/")) {
    return new URL(path, runtimeConfig.api_base_url).toString();
  }

  const normalizedBaseUrl = runtimeConfig.api_base_url.endsWith("/")
    ? runtimeConfig.api_base_url
    : `${runtimeConfig.api_base_url}/`;

  return new URL(path, normalizedBaseUrl).toString();
}

export async function buildApiUrl(path: string): Promise<string> {
  if (path.startsWith("http://") || path.startsWith("https://")) {
    return path;
  }

  const runtimeConfig = await getRuntimeConfig();
  return joinApiBaseUrl(runtimeConfig.api_base_url, path);
}

export async function buildApiWebSocketUrl(path: string): Promise<string> {
  if (path.startsWith("ws://") || path.startsWith("wss://")) {
    return path;
  }

  const httpUrl =
    path.startsWith("http://") || path.startsWith("https://")
      ? path
      : await buildApiUrl(path);
  const url = new URL(httpUrl);

  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";

  return url.toString();
}

export function resetApiRuntimeConfigForTests(): void {
  runtimeConfigPromise = null;
}

async function fetchWithTimeout(
  input: RequestInfo | URL,
  init: RequestInit,
  timeoutMs: number = DEFAULT_API_REQUEST_TIMEOUT_MS,
): Promise<Response> {
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
    return fetch(input, init);
  }

  const controller = new AbortController();
  const timeoutId = globalThis.setTimeout(() => {
    controller.abort(new DOMException("Request timed out.", "AbortError"));
  }, timeoutMs);
  const upstreamSignal = init?.signal;

  if (upstreamSignal != null) {
    if (upstreamSignal.aborted) {
      controller.abort(upstreamSignal.reason);
    } else {
      upstreamSignal.addEventListener(
        "abort",
        () => {
          controller.abort(upstreamSignal.reason);
        },
        { once: true },
      );
    }
  }

  try {
    return await fetch(input, {
      ...init,
      signal: controller.signal,
    });
  } finally {
    globalThis.clearTimeout(timeoutId);
  }
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...options.headers,
  };

  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  if (options.accessToken !== undefined) {
    headers.Authorization = `Bearer ${options.accessToken}`;
  }

  const response = await fetchWithTimeout(
    await buildApiUrl(path),
    {
    method: options.method ?? (options.body === undefined ? "GET" : "POST"),
    headers,
    body:
      options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
    },
    options.timeoutMs,
  );

  const rawBody = await response.text();
  const parsedBody = parseJsonBody(rawBody);

  if (!response.ok) {
    const detail =
      typeof (parsedBody as ErrorPayload | null)?.detail === "string"
        ? (parsedBody as ErrorPayload).detail!
        : response.statusText || "Request failed";

    throw new ApiError(response.status, detail);
  }

  return parsedBody as T;
}

export async function apiFetch(
  path: string,
  options: ApiFetchOptions = {},
): Promise<Response> {
  const headers: Record<string, string> = {
    ...options.headers,
  };

  if (options.accessToken !== undefined) {
    headers.Authorization = `Bearer ${options.accessToken}`;
  }

  const response = await fetchWithTimeout(
    await buildApiUrl(path),
    {
      method: options.method ?? "GET",
      headers,
      signal: options.signal,
    },
    options.timeoutMs,
  );

  if (!response.ok) {
    const rawBody = await response.text();
    let detail = response.statusText || "Request failed";
    try {
      const parsed = parseJsonBody(rawBody) as ErrorPayload | null;
      if (typeof parsed?.detail === "string") {
        detail = parsed.detail;
      }
    } catch {
      if (rawBody.trim().length > 0) {
        detail = rawBody.trim();
      }
    }
    throw new ApiError(response.status, detail);
  }

  return response;
}
