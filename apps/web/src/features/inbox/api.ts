import type { components } from "@synapsex/api-client";

type InboxPage = components["schemas"]["InboxPage"];
export type InboxItem = components["schemas"]["InboxItem"];

export class InboxError extends Error {
  constructor(readonly status: number) {
    super(status === 409
      ? "Запись уже изменилась. Загрузите текущую версию перед сохранением."
      : status === 401 ? "Войдите снова, чтобы продолжить."
      : status === 403 || status === 404 ? "Действие недоступно."
      : "Не удалось выполнить запрос. Попробуйте ещё раз.");
  }
}

function endpoint(workspaceId: string, itemId?: string) {
  const root = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/inbox`;
  return itemId ? `${root}/${encodeURIComponent(itemId)}` : root;
}

async function json<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, { cache: "no-store", ...options });
  if (!response.ok) throw new InboxError(response.status);
  return response.json();
}

export function listInbox(workspaceId: string, signal?: AbortSignal, cursor?: string) {
  const query = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return json<InboxPage>(endpoint(workspaceId) + query, { signal });
}

export function getInboxItem(workspaceId: string, itemId: string) {
  return json<InboxItem>(endpoint(workspaceId, itemId));
}

async function write<T>(url: string, body: string, method: "POST" | "PATCH", headers: Record<string, string>) {
  const session = await json<components["schemas"]["SessionInfo"]>("/api/v1/session");
  return json<T>(url, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": session.csrf_token,
      ...headers,
    },
    body: JSON.stringify({ body }),
  });
}

export function createInboxItem(workspaceId: string, body: string, key: string) {
  return write<InboxItem>(endpoint(workspaceId), body, "POST", { "Idempotency-Key": key });
}

export function editInboxItem(item: InboxItem, body: string) {
  return write<InboxItem>(endpoint(item.workspace_id, item.id), body, "PATCH", {
    "If-Match": `"${item.version}"`,
  });
}

export function inboxErrorMessage(error: unknown) {
  if (!navigator.onLine) return "Нет подключения. Введённый текст сохранён в этой вкладке.";
  return error instanceof InboxError ? error.message : "Не удалось связаться с сервером. Повторите попытку.";
}
