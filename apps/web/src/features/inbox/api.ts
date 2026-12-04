import type { components } from "@synapsex/api-client";
import { json, write } from "../../shared/workspace-api";

type InboxPage = components["schemas"]["InboxPage"];
export type InboxItem = components["schemas"]["InboxItem"];
export type InboxKind = NonNullable<components["schemas"]["InboxInput"]["kind"]>;

function endpoint(workspaceId: string, itemId?: string) {
  const root = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/inbox`;
  return itemId ? `${root}/${encodeURIComponent(itemId)}` : root;
}

export function listInbox(workspaceId: string, signal?: AbortSignal, cursor?: string) {
  const query = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return json<InboxPage>(endpoint(workspaceId) + query, { signal });
}

export function getInboxItem(workspaceId: string, itemId: string) {
  return json<InboxItem>(endpoint(workspaceId, itemId));
}

export function createInboxItem(workspaceId: string, body: string, key: string, kind: InboxKind) {
  return write<InboxItem>(endpoint(workspaceId), { body, kind }, "POST", { "Idempotency-Key": key });
}

export function editInboxItem(item: InboxItem, body: string) {
  return write<InboxItem>(endpoint(item.workspace_id, item.id), { body }, "PATCH", {
    "If-Match": `"${item.version}"`,
  });
}

export function convertInboxItem(item: InboxItem) {
  return write<components["schemas"]["Task"]>(endpoint(item.workspace_id, item.id) + "/task", undefined, "POST");
}
