export function getApiBaseUrl(): string {
  return (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(
    /\/+$/,
    "",
  );
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

interface ApiFetchOptions extends RequestInit {
  token?: string | null;
}

export async function apiFetch<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<T> {
  const { token, headers, ...rest } = options;
  const reqHeaders = new Headers(headers);
  const isFormData =
    typeof FormData !== "undefined" && rest.body instanceof FormData;
  if (!reqHeaders.has("Content-Type") && rest.body && !isFormData) {
    reqHeaders.set("Content-Type", "application/json");
  }
  if (token) {
    reqHeaders.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(`${getApiBaseUrl()}${path}`, {
    ...rest,
    headers: reqHeaders,
    cache: "no-store",
  });

  if (res.status === 204) {
    return undefined as T;
  }

  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    if (data && typeof data === "object") {
      const record = data as Record<string, unknown>;
      if (
        record.error &&
        typeof record.error === "object" &&
        typeof (record.error as Record<string, unknown>).message === "string"
      ) {
        message = (record.error as Record<string, unknown>).message as string;
      } else if (typeof record.detail === "string") {
        message = record.detail;
      } else if (Array.isArray(record.detail) && record.detail.length > 0) {
        const first = record.detail[0] as Record<string, unknown>;
        if (typeof first?.msg === "string") {
          message = first.msg;
        }
      }
    }
    throw new ApiError(message, res.status);
  }

  return data as T;
}
