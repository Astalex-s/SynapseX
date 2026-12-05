import type { components } from "@synapsex/api-client";

export class WorkspaceApiError extends Error {
  constructor(readonly status: number, detail?: string) {
    super(detail ?? (status === 409
      ? "Запись уже изменилась. Загрузите текущую версию перед сохранением."
      : status === 401 ? "Войдите снова, чтобы продолжить."
      : status === 403 || status === 404 ? "Действие недоступно."
      : "Не удалось выполнить запрос. Попробуйте ещё раз."));
  }
}

export async function json<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, { cache: "no-store", ...options });
  if (!response.ok) {
    const problem: { detail?: string } | null =
      response.headers.get("content-type")?.includes("application/problem+json")
        ? await response.json().catch(() => null) : null;
    throw new WorkspaceApiError(response.status, response.status === 422 ? problem?.detail : undefined);
  }
  return response.json();
}

export async function write<T>(url: string, body: object | undefined, method: "POST" | "PATCH" | "PUT", headers: Record<string, string> = {}) {
  const session = await json<components["schemas"]["SessionInfo"]>("/api/v1/session");
  return json<T>(url, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": session.csrf_token,
      ...headers,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function workspaceErrorMessage(error: unknown) {
  if (!navigator.onLine) return "Нет подключения. Повторите попытку после восстановления сети.";
  return error instanceof WorkspaceApiError ? error.message : "Не удалось связаться с сервером. Повторите попытку.";
}
