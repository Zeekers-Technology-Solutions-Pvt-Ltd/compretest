// Minimal axios-like client (get/post/put/delete -> { data }) backed by fetch.
// Attaches the auth token from localStorage automatically, mirroring how
// AuthContext stores it after login.

import { resolveApiBase } from "./base";

// "/api" (proxied by next.config.ts) when NEXT_PUBLIC_API_URL is empty -- see ./base.js.
const BASE = resolveApiBase();

async function request(method, path, { data, params } = {}) {
  let url = BASE + path;

  if (params && Object.keys(params).length) {
    const qs = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null)
    ).toString();
    if (qs) url += (url.includes("?") ? "&" : "?") + qs;
  }

  const headers = { "Content-Type": "application/json" };
  // Guarded for SSR: this module can be imported by client components that
  // Next still renders once on the server before hydration, and
  // `localStorage` doesn't exist in that environment.
  const token = typeof window !== "undefined" ? localStorage.getItem("token") : null;
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const res = await fetch(url, {
    method,
    headers,
    body: data !== undefined ? JSON.stringify(data) : undefined,
  });

  let body = null;
  if (res.status !== 204) {
    body = await res.json().catch(() => null);
  }

  if (!res.ok) {
    const err = new Error(body?.detail || "Request failed");
    err.response = { status: res.status, data: body };
    throw err;
  }

  return { data: body };
}

const api = {
  get: (path, config) => request("GET", path, config),
  post: (path, data, config) => request("POST", path, { ...config, data }),
  put: (path, data, config) => request("PUT", path, { ...config, data }),
  delete: (path, config) => request("DELETE", path, config),
};

export default api;
