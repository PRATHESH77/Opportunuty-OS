const rawApiBase = (import.meta.env.VITE_API_BASE_URL || "/api/v1").trim().replace(/\/$/, "");
const API_BASE =
  rawApiBase.startsWith("http") && !rawApiBase.endsWith("/api/v1")
    ? `${rawApiBase}/api/v1`
    : rawApiBase;
const WORKSPACE_KEY = "oos.workspace";
const TOKEN_KEY = "oos.access_token";

let workspaceId: string | null = (() => {
  try {
    return window.localStorage.getItem(WORKSPACE_KEY);
  } catch {
    return null;
  }
})();

let accessToken: string | null = (() => {
  try {
    return window.sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
})();

export function setWorkspaceId(id: string | null) {
  workspaceId = id;
  try {
    if (id) window.localStorage.setItem(WORKSPACE_KEY, id);
    else window.localStorage.removeItem(WORKSPACE_KEY);
  } catch {
    /* storage unavailable */
  }
}

export function getWorkspaceId() {
  return workspaceId;
}

export function setAccessToken(token: string | null) {
  accessToken = token;
  try {
    if (token) window.sessionStorage.setItem(TOKEN_KEY, token);
    else window.sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable */
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

type Options = {
  method?: string;
  body?: unknown;
  signal?: AbortSignal;
  raw?: boolean;
};

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (workspaceId) headers["X-Workspace-Id"] = workspaceId;
  if (accessToken) headers["Authorization"] = `Bearer ${accessToken}`;

  const response = await fetch(`${API_BASE}${path}`, {
    method: options.method ?? "GET",
    headers,
    credentials: "include",
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
  });

  if (response.status === 401 && !path.startsWith("/auth/login") && !path.startsWith("/auth/me")) {
    setAccessToken(null);
    window.dispatchEvent(new CustomEvent("oos:unauthorized"));
  }

  const text = await response.text();

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    if (text.trim()) {
      try {
        const data = JSON.parse(text);
        if (typeof data.detail === "string") message = data.detail;
        else if (Array.isArray(data.detail)) message = data.detail.map((d: { msg?: string }) => d.msg).join(", ");
      } catch {
        if (!text.trim().startsWith("<")) message = text.trim().slice(0, 200);
      }
    }
    throw new ApiError(response.status, message);
  }

  if (response.status === 204) return undefined as T;
  if (options.raw) return text as T;

  if (!text.trim()) {
    throw new ApiError(
      response.status || 502,
      "Backend returned an empty response. Ensure your FastAPI server is running and VITE_API_BASE_URL is configured.",
    );
  }
  const trimmed = text.trimStart().toLowerCase();
  if (trimmed.startsWith("<!doctype") || trimmed.startsWith("<html")) {
    throw new ApiError(
      502,
      "Received HTML instead of API JSON. Set VITE_API_BASE_URL on your frontend host to point to your backend /api/v1 URL.",
    );
  }

  try {
    return JSON.parse(text) as T;
  } catch {
    throw new ApiError(502, "Server returned an invalid JSON response.");
  }
}

export const get = <T>(path: string, signal?: AbortSignal) => api<T>(path, { signal });
export const post = <T>(path: string, body?: unknown) => api<T>(path, { method: "POST", body });
export const put = <T>(path: string, body?: unknown) => api<T>(path, { method: "PUT", body });
export const patch = <T>(path: string, body?: unknown) => api<T>(path, { method: "PATCH", body });
export const del = <T>(path: string) => api<T>(path, { method: "DELETE" });

export async function download(path: string): Promise<Blob> {
  const headers: Record<string, string> = {};
  if (workspaceId) headers["X-Workspace-Id"] = workspaceId;
  if (accessToken) headers["Authorization"] = `Bearer ${accessToken}`;
  const response = await fetch(`${API_BASE}${path}`, { headers, credentials: "include" });
  if (!response.ok) {
    let message = `Download failed (${response.status})`;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") message = data.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(response.status, message);
  }
  return response.blob();
}
