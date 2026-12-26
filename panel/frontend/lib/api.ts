/** All calls go to the same address, so the session cookie is enough. */

export class ApiError extends Error {
  status: number;
  fields: Record<string, string>;

  constructor(status: number, message: string, fields: Record<string, string> = {}) {
    super(message);
    this.status = status;
    this.fields = fields;
  }
}

let csrf = "";

async function token(): Promise<string> {
  if (!csrf) csrf = (await get<{ csrf: string }>("auth/config")).csrf;
  return csrf;
}

/** Django REST errors are a list, {detail}, or {field: [messages]}. */
export function readError(status: number, body: unknown): ApiError {
  const fields: Record<string, string> = {};
  let message = "";
  const flat = (value: unknown): string =>
    Array.isArray(value) ? value.map(flat).join(" ") : typeof value === "string" ? value : JSON.stringify(value);
  if (Array.isArray(body)) message = flat(body);
  else if (body && typeof body === "object") {
    for (const [name, value] of Object.entries(body)) {
      if (name === "detail" || name === "non_field_errors") message = flat(value);
      else fields[name] = flat(value);
    }
  }
  if (!message) message = Object.values(fields)[0] ?? "";
  if (!message)
    message =
      status >= 500
        ? "The panel server had a problem. Check its log, then try again."
        : `The request failed (${status}).`;
  return new ApiError(status, message, fields);
}

async function call(method: string, path: string, body?: unknown, retry = true): Promise<Response> {
  const headers: Record<string, string> = {};
  if (method !== "GET") headers["X-CSRFToken"] = await token();
  const form = body instanceof FormData;
  if (body !== undefined && !form) headers["Content-Type"] = "application/json";
  let reply: Response;
  try {
    reply = await fetch(`/api/${path}`, {
      method,
      headers,
      body: form ? body : body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(0, "The panel can't be reached. Check your connection.");
  }
  if (reply.ok) return reply;
  const error = readError(reply.status, await reply.json().catch(() => null));
  // The token changes at sign-in, which may have happened in another tab.
  if (reply.status === 403 && /csrf/i.test(error.message) && retry) {
    csrf = "";
    return call(method, path, body, false);
  }
  throw error;
}

async function json<T>(reply: Response): Promise<T> {
  const text = await reply.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const get = async <T>(path: string) => json<T>(await call("GET", path));
export const post = async <T = void>(path: string, body: unknown = {}) => json<T>(await call("POST", path, body));
export const patch = async <T = void>(path: string, body: unknown) => json<T>(await call("PATCH", path, body));
export const put = async <T = void>(path: string, body: unknown) => json<T>(await call("PUT", path, body));
export const del = async (path: string) => void (await call("DELETE", path));
export const blob = async (path: string, body: unknown = {}) => (await call("POST", path, body)).blob();

export function forgetToken() {
  csrf = "";
}
