"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import common from "../../shared/record-list.module.css";
import { json, workspaceErrorMessage, write } from "../../shared/workspace-api";

type Conversation = components["schemas"]["Conversation"];
type ConversationPage = components["schemas"]["ConversationPage"];
type ChatMessage = components["schemas"]["ChatMessage"];
type MessagePage = components["schemas"]["MessagePage"];

export function Conversations({ workspaceId, canEdit, context }: {
  workspaceId: string; canEdit: boolean; context?: { kind: "order" | "project"; id: string };
}) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/ai/conversations`;
  const [selected, setSelected] = useState<Conversation>();
  const target = context ? { [`${context.kind}_id`]: context.id } : {};
  return <>
    {context && <div className={common.actions}>
      <a href={`#${context.kind === "order" ? "clients" : "projects"}/${context.id}`}>
        {context.kind === "order" ? "Вернуться к заказу" : "Вернуться к проекту"}
      </a>
      <h2>{context.kind === "order" ? "Диалоги заказа" : "Диалоги проекта"}</h2>
    </div>}
    {selected ? <History key={selected.id} conversation={selected}
    url={`${url}/${selected.id}/messages`} canEdit={canEdit} onBack={() => setSelected(undefined)} />
    : <ConversationList url={url} target={target} canEdit={canEdit} onOpen={setSelected} />}
  </>;
}

function ConversationList({ url, target, canEdit, onOpen }: {
  url: string; target: Record<string, string>; canEdit: boolean; onOpen: (conversation: Conversation) => void;
}) {
  const [page, setPage] = useState<ConversationPage>();
  const [title, setTitle] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const [revision, setRevision] = useState(0);
  const attempt = useRef<{ title: string; key: string } | undefined>(undefined);
  const listUrl = Object.keys(target).length ? `${url}?${new URLSearchParams(target)}` : url;

  useEffect(() => {
    const request = new AbortController();
    void json<ConversationPage>(listUrl, { signal: request.signal }).then((result) => {
      if (!request.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => { if (!request.signal.aborted) setBusy(false); });
    return () => request.abort();
  }, [listUrl, revision]);

  async function more(after: string) {
    setBusy(true);
    setError("");
    try {
      const next = await json<ConversationPage>(`${url}?${new URLSearchParams({ ...target, after })}`);
      setPage((previous) => ({ ...next, items: [...(previous?.items ?? []), ...next.items] }));
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = title.trim();
    if (!name || busy) return;
    if (attempt.current?.title !== name) attempt.current = { title: name, key: crypto.randomUUID() };
    setBusy(true);
    setError("");
    try {
      onOpen(await write<Conversation>(url, { title: name, ...target }, "POST", { "Idempotency-Key": attempt.current.key }));
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <section aria-label="Личные диалоги">
    {canEdit && (page || busy) && <form className={common.editor} onSubmit={create}>
      <label>Название диалога <input value={title} required maxLength={160} disabled={busy}
        onChange={(event) => setTitle(event.target.value)} /></label>
      <button disabled={busy || !title.trim()}>Создать диалог</button>
    </form>}
    {busy && <p role="status">Обновляем диалоги…</p>}
    {error && <><p role="alert">{error}</p><button type="button" disabled={busy} onClick={() => {
      setError("");
      setBusy(true);
      setRevision((value) => value + 1);
    }}>Обновить список</button></>}
    {!busy && !error && page?.items.length === 0 && <p>Диалогов пока нет.</p>}
    <ul className={common.items}>{page?.items.map((item) => <li key={item.id}>
      <button type="button" onClick={() => onOpen(item)} style={{ overflowWrap: "anywhere", maxWidth: "100%" }}>
        {item.title}
      </button>
    </li>)}</ul>
    {page?.next_cursor && <button type="button" disabled={busy}
      onClick={() => page.next_cursor && void more(page.next_cursor)}>Ещё диалоги</button>}
  </section>;
}

function History({ conversation, url, canEdit, onBack }: {
  conversation: Conversation; url: string; canEdit: boolean; onBack: () => void;
}) {
  const [page, setPage] = useState<MessagePage>();
  const [body, setBody] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const [revision, setRevision] = useState(0);
  const attempt = useRef<{ body: string; key: string } | undefined>(undefined);

  useEffect(() => {
    const request = new AbortController();
    void json<MessagePage>(url, { signal: request.signal }).then((result) => {
      if (!request.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => { if (!request.signal.aborted) setBusy(false); });
    return () => request.abort();
  }, [url, revision]);

  async function older(before: number) {
    setBusy(true);
    setError("");
    try {
      const next = await json<MessagePage>(`${url}?before=${before}`);
      setPage((previous) => ({ ...next, items: [...(previous?.items ?? []), ...next.items] }));
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function append(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!body.trim() || busy || !page) return;
    // Keep the key across failures in case the server saved the message before the connection dropped.
    if (attempt.current?.body !== body) attempt.current = { body, key: crypto.randomUUID() };
    setBusy(true);
    setError("");
    try {
      const message = await write<ChatMessage>(url, { body }, "POST", { "Idempotency-Key": attempt.current.key });
      setPage((previous) => previous && {
        ...previous, items: [message, ...previous.items.filter((item) => item.id !== message.id)],
      });
      attempt.current = undefined;
      setBody("");
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <section aria-label="История диалога">
    <button type="button" disabled={busy && Boolean(page)} onClick={onBack}>Все диалоги</button>
    <h2 style={{ overflowWrap: "anywhere" }}>{conversation.title}</h2>
    <p>Ответы AI станут доступны после подключения провайдера.</p>
    {busy && <p role="status">Обновляем сообщения…</p>}
    {error && <><p role="alert">{error}</p><button type="button" disabled={busy} onClick={() => {
      setError("");
      setBusy(true);
      setRevision((value) => value + 1);
    }}>Обновить историю</button></>}
    {!busy && !error && page?.items.length === 0 && <p>Сообщений пока нет.</p>}
    {page?.next_cursor && <button type="button" disabled={busy}
      onClick={() => page.next_cursor && void older(page.next_cursor)}>Ранее</button>}
    <ol className={common.items} aria-label="Сообщения">{page?.items.slice().reverse().map((item) =>
      <li key={item.id}><p>{item.body}</p></li>)}</ol>
    {canEdit && <form className={common.editor} onSubmit={append}>
      <label>Сообщение <textarea value={body} rows={4} maxLength={8000} disabled={busy}
        onChange={(event) => setBody(event.target.value)} /></label>
      <button disabled={busy || !page || !body.trim()}>Сохранить сообщение</button>
    </form>}
  </section>;
}
