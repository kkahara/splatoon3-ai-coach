/** Resolve API and media paths against an optional Vite API base.

The default empty base keeps same-origin `/api/...` requests and cookies.
Absolute URLs, including backend-issued upload grants, are returned unchanged.
*/

export function configuredApiBase(env = readViteEnv()) {
  const raw = typeof env?.VITE_API_BASE === "string" ? env.VITE_API_BASE : "";
  return raw.trim().replace(/\/+$/, "");
}

export function apiUrl(path, base = configuredApiBase()) {
  const value = String(path ?? "");
  if (/^https?:\/\//i.test(value)) {
    return value;
  }
  const prefix = typeof base === "string" ? base.trim().replace(/\/+$/, "") : "";
  if (!prefix) {
    return value;
  }
  if (!value) {
    return prefix;
  }
  return value.startsWith("/") ? `${prefix}${value}` : `${prefix}/${value}`;
}

function readViteEnv() {
  try {
    return import.meta.env;
  } catch {
    return undefined;
  }
}
