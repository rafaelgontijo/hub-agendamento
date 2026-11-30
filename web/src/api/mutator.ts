export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly payload?: unknown;

  constructor(status: number, message: string, code?: string, payload?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.payload = payload;
  }
}

let refreshInFlight: Promise<boolean> | null = null;

async function attemptSessionRefresh(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = fetch("/api/v1/auth/refresh", {
      method: "POST",
      credentials: "include",
    })
      .then((res) => res.ok)
      .catch(() => false)
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

function isAuthEndpoint(url: string): boolean {
  return (
    url.includes("/api/v1/auth/login") ||
    url.includes("/api/v1/auth/refresh") ||
    url.includes("/api/v1/auth/logout")
  );
}

function extractErrorDetails(
  status: number,
  body: unknown,
): { message: string; code?: string } {
  if (body && typeof body === "object") {
    const record = body as Record<string, unknown>;
    const detail = record.detail;
    const code = typeof record.code === "string" ? record.code : undefined;

    if (typeof detail === "string" && detail.trim()) {
      return { message: detail, code };
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as Record<string, unknown> | undefined;
      if (first && typeof first.msg === "string") {
        return { message: first.msg, code };
      }
    }
  }
  return { message: `Erro na requisição (HTTP ${status})` };
}

export async function customFetch<T>(
  url: string,
  options: RequestInit = {},
): Promise<T> {
  const execute = () =>
    fetch(url, {
      ...options,
      credentials: "include",
    });

  let response = await execute();

  if (response.status === 401 && !isAuthEndpoint(url)) {
    const refreshed = await attemptSessionRefresh();
    if (refreshed) {
      response = await execute();
    }
  }

  const rawText = [204, 205, 304].includes(response.status)
    ? ""
    : await response.text();

  let parsed: unknown = undefined;
  if (rawText) {
    try {
      parsed = JSON.parse(rawText);
    } catch {
      parsed = rawText;
    }
  }

  if (!response.ok) {
    const { message, code } = extractErrorDetails(response.status, parsed);
    throw new ApiError(response.status, message, code, parsed);
  }

  return parsed as T;
}

export default customFetch;
