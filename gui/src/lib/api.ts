import type { Envelope } from "../types/api";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function token(): string {
  const value = document.querySelector<HTMLMetaElement>('meta[name="sentinel-token"]')?.content ?? "";
  // under `npm run dev` the placeholder survives and Vite's proxy adds the header
  return value.startsWith("__") ? "" : value;
}

async function request<T>(path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  const t = token();
  if (t) headers["X-Sentinel-Token"] = t;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "The server is not answering. Start it with: bash scripts/gui.sh");
  }
  const doc = await response.json().catch(() => null);
  if (!response.ok || !doc?.ok) {
    const hint = response.status === 401 ? " Reload the page: the server was restarted." : "";
    throw new ApiError(response.status, (doc?.error ?? `HTTP ${response.status}`) + hint);
  }
  return doc as T;
}

export const get = <T,>(path: string) => request<Envelope<T>>(path);
export const post = <T,>(path: string, body: unknown) => request<T>(path, body);
