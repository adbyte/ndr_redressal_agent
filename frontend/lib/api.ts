export class ApiRequestError extends Error {
  constructor(message: string, public readonly status: number) {
    super(message);
    this.name = "ApiRequestError";
  }
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  opsToken?: string,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (opsToken) {
    headers.set("X-Ops-Token", opsToken);
  }
  const response = await fetch(path, { ...options, headers, cache: "no-store" });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const message =
      (typeof body.detail === "string" && body.detail) ||
      body.error?.message ||
      `Request failed (${response.status})`;
    throw new ApiRequestError(message, response.status);
  }
  return response.json() as Promise<T>;
}

export function rangeQuery(rangeKey: string, dateFrom?: string, dateTo?: string): string {
  const params = new URLSearchParams();
  params.set("range", rangeKey);
  if (rangeKey === "custom") {
    if (dateFrom) params.set("date_from", dateFrom);
    if (dateTo) params.set("date_to", dateTo);
  }
  return params.toString();
}
