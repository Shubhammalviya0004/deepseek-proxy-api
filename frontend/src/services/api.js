export const API_BASE = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/$/, "");

export class ApiError extends Error {
  constructor(message, status, code, proxyAuth, retryAfter) {
    super(message);
    Object.assign(this, { status, code, proxyAuth, retryAfter });
  }
}

export async function apiRequest(
  path,
  { key, body, signal, method = "GET", onAuthFailure } = {},
) {
  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      signal,
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      headers: {
        ...(body ? { "Content-Type": "application/json" } : {}),
        ...(key ? { Authorization: `Bearer ${key}` } : {}),
      },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
  } catch (error) {
    if (error.name === "AbortError" || signal?.aborted) throw error;
    throw new ApiError(
      `Cannot connect to the API at ${API_BASE}. Check that the backend is running and this site's address is allowed.`,
      0,
      "NETWORK_ERROR",
      false,
    );
  }
  if (!response.ok) {
    let data;
    try {
      data = await response.json();
    } catch {
      data = {};
    }
    const proxy = response.headers.get("X-Response-Origin") === "proxy";
    const proxyAuth =
      proxy &&
      response.status === 401 &&
      data.error?.code === "INVALID_API_KEY";
    if (proxyAuth) onAuthFailure?.();
    const retry = response.headers.get("Retry-After");
    const message =
      data.error?.message ||
      `Request failed (${response.status}). Please try again.`;
    throw new ApiError(
      message + (retry ? ` Retry after ${retry}s.` : ""),
      response.status,
      data.error?.code,
      proxyAuth,
      retry,
    );
  }
  return response;
}

export async function copyText(value) {
  if (!navigator.clipboard)
    throw new Error(
      "Clipboard unavailable. Select and copy the text manually.",
    );
  await navigator.clipboard.writeText(value);
}
