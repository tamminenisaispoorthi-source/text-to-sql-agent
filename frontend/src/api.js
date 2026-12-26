// Thin wrapper around the FastAPI endpoints. Every call sends the API key
// (if one is set) in the X-API-Key header, like any other API client.

const KEY_STORAGE = "t2s.apiKey"; // sessionStorage: forgotten when the tab closes

export function loadKey() {
  return sessionStorage.getItem(KEY_STORAGE) || "";
}

export function saveKey(key) {
  sessionStorage.setItem(KEY_STORAGE, key);
}

/** Returns { ok, status, data, retryAfter }. Never throws for HTTP errors. */
export async function apiFetch(path, { key, body } = {}) {
  const headers = {};
  if (key) headers["X-API-Key"] = key;
  if (body) headers["Content-Type"] = "application/json";

  const res = await fetch(path, {
    method: body ? "POST" : "GET",
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try {
    data = await res.json();
  } catch {
    // non-JSON body
  }
  return { ok: res.ok, status: res.status, data, retryAfter: res.headers.get("Retry-After") };
}

/** A human-readable message for a failed call. */
export function describeError({ status, data, retryAfter }) {
  if (status === 401) return "Missing or invalid API key. Enter it at the top right and press Connect.";
  if (status === 429) return `Rate limit exceeded.${retryAfter ? ` Try again in ${retryAfter} s.` : ""}`;
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d.msg).join("; ");
  return `Request failed (HTTP ${status}).`;
}
