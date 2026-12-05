"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import common from "../../shared/record-list.module.css";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";
import styles from "./orders.module.css";

type Input = components["schemas"]["ClientInput"];
type Client = components["schemas"]["Client"];
type Page = components["schemas"]["ClientsPage"];
type Notes = components["schemas"]["NotesPage"];
type Note = components["schemas"]["ClientNote"];
const statuses = { new: "Новый", contacted: "Связались", active: "Активный",
  inactive: "Неактивный", archived: "Архив" } satisfies Record<Input["status"], string>;
const fields = { name: "Имя", company: "Компания", niche: "Ниша", source: "Источник" } as const;
const textFields = { contacts: "Контакты", message_template: "Шаблон сообщения" } as const;
const formatDate = new Intl.DateTimeFormat("ru", { dateStyle: "short", timeStyle: "short" });

function stripClient({ id: _id, version: _version, ...fields }: Client): Input {
  return fields;
}

export function Clients({ workspaceId, kind, canEdit }: {
  workspaceId: string; kind: Input["kind"]; canEdit: boolean;
}) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/clients`;
  const [query, setQuery] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [cards, setCards] = useState<Page>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string | null>();
  const trigger = useRef<HTMLButtonElement | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const request = useRef<AbortController | null>(null);
  const listUrl = `${url}?${new URLSearchParams({ kind, search: query })}`;

  function reload() {
    request.current?.abort();
    setCards(undefined);
    setError("");
    setLoading(true);
    setRefresh((value) => value + 1);
  }

  useEffect(() => {
    const pending = new AbortController();
    request.current = pending;
    void json<Page>(listUrl, { signal: pending.signal }).then((result) => {
      if (!pending.signal.aborted) setCards(result);
    }).catch((failure: unknown) => {
      if (!pending.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => { if (!pending.signal.aborted) setLoading(false); });
    return () => request.current?.abort();
  }, [listUrl, refresh]);

  async function more(after: string) {
    const pending = new AbortController();
    request.current = pending;
    setLoading(true);
    setError("");
    try {
      const next = await json<Page>(`${listUrl}&after=${encodeURIComponent(after)}`, { signal: pending.signal });
      if (!pending.signal.aborted) setCards((page) => ({ ...next, items: [...(page?.items ?? []), ...next.items] }));
    } catch (failure) {
      if (!pending.signal.aborted) setError(workspaceErrorMessage(failure));
    } finally { if (!pending.signal.aborted) setLoading(false); }
  }

  function close() {
    setSelected(undefined);
    requestAnimationFrame(() => (trigger.current?.isConnected ? trigger.current : root.current)?.focus());
  }

  return <div ref={root} tabIndex={-1} className={styles.registry}>
    <div className={styles.toolbar}>
      <form className={styles.filters} onSubmit={(event) => {
        event.preventDefault();
        const search = new FormData(event.currentTarget).get("search");
        setQuery(typeof search === "string" ? search.trim() : "");
        reload();
      }}>
        <label>Имя или компания <input type="search" name="search" maxLength={100} /></label>
        <button disabled={loading}>Найти</button>
      </form>
      {canEdit && <IconAction icon="add" label={kind === "lead" ? "Новый лид" : "Новый клиент"} aria-haspopup="dialog"
        onClick={(event) => { trigger.current = event.currentTarget; setSelected(null); }} />}
    </div>
    <div className={styles.results} role="region" aria-label={kind === "lead" ? "Список лидов" : "Список клиентов"} tabIndex={0}>
      {loading && <p role="status">Загружаем карточки…</p>}
      {error && <><p role="alert">{error}</p><button type="button" onClick={reload}>Обновить</button></>}
      {!loading && !error && !cards?.items.length && <p>Карточки не найдены.</p>}
      {cards?.items.length ? <ul className={styles.rows} data-compact="true">
        {cards.items.map((item) => <li key={item.id}>
          <button type="button" aria-haspopup="dialog" onClick={(event) => {
            trigger.current = event.currentTarget;
            setSelected(item.id);
          }}>{item.name}</button>
          <span>{item.company}</span><span>{statuses[item.status]}</span>
        </li>)}
      </ul> : null}
      {cards?.next_cursor && <button type="button" disabled={loading}
        onClick={() => { if (cards.next_cursor) void more(cards.next_cursor); }}>Показать ещё</button>}
    </div>
    {selected !== undefined && <ClientDialog url={url} id={selected} kind={kind} canEdit={canEdit}
      onClose={close} onSaved={() => { close(); reload(); }} />}
  </div>;
}

function ClientDialog({ url, id, kind, canEdit, onClose, onSaved }: {
  url: string; id: string | null; kind: Input["kind"]; canEdit: boolean;
  onClose: () => void; onSaved: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const creation = useRef<{ key: string; payload: string } | null>(null);
  const [base, setBase] = useState<Client>();
  const [draft, setDraft] = useState<Input>({
    kind, status: "new", name: "", company: "", niche: "", source: "", contacts: "", message_template: "",
  });
  const [loading, setLoading] = useState(Boolean(id));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const endpoint = id ? `${url}/${encodeURIComponent(id)}` : url;

  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);

  useEffect(() => {
    if (!id) return;
    const request = new AbortController();
    void json<Client>(endpoint, { signal: request.signal }).then((result) => {
      if (request.signal.aborted) return;
      setBase(result);
      setDraft(stripClient(result));
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [id, endpoint]);

  async function reload() {
    setBusy(true);
    try {
      const current = await json<Client>(endpoint);
      const edits = base ? Object.fromEntries(Object.entries(draft).filter(([field, value]) =>
        value !== base[field as keyof Input],
      )) : {};
      setBase(current);
      setDraft({ ...stripClient(current), ...edits });
      setConflict(false);
      setError("");
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || conflict || !canEdit) return;
    const payload = JSON.stringify(draft);
    if (!id && creation.current?.payload !== payload) creation.current = { payload, key: crypto.randomUUID() };
    setBusy(true);
    setError("");
    try {
      await write<Client>(endpoint, draft, id ? "PATCH" : "POST", id
        ? { "If-Match": `"${base?.version}"` } : { "Idempotency-Key": creation.current?.key ?? "" });
      onSaved();
    } catch (failure) {
      setConflict(Boolean(id) && failure instanceof WorkspaceApiError && failure.status === 409);
      setError(workspaceErrorMessage(failure));
    } finally { setBusy(false); }
  }

  return <dialog ref={dialog} aria-labelledby="client-title" onCancel={(event) => {
    event.preventDefault();
    if (!busy) onClose();
  }}>
    <div className={styles.dialogHead}>
      <h2 id="client-title">{id ? "Карточка" : kind === "lead" ? "Новый лид" : "Новый клиент"}</h2>
      <IconAction icon="close" label="Закрыть карточку" disabled={busy} onClick={onClose} />
    </div>
    {loading && <p role="status">Загружаем карточку…</p>}
    {error && <p role="alert">{error}</p>}
    {(conflict || (id && !loading && !base)) &&
      <button disabled={busy} type="button" onClick={() => void reload()}>Загрузить текущую версию</button>}
    {(!id || base) && <form className={common.editor} onSubmit={submit}>
      <div className={styles.fields}>
        {Object.entries(fields).map(([field, label]) => {
          const key = field as keyof typeof fields;
          return <label key={key}>{label}<input required={key === "name"} maxLength={key === "source" ? 500 : 200}
            readOnly={!canEdit || busy} value={draft[key]} onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} /></label>;
        })}
        <label>Тип <select value={draft.kind} disabled={!canEdit || busy}
          onChange={(event) => setDraft({ ...draft, kind: event.target.value === "client" ? "client" : "lead" })}>
          <option value="lead">Лид</option><option value="client">Клиент</option>
        </select></label>
        <label>Статус <select value={draft.status} disabled={!canEdit || busy} onChange={(event) => {
          const value = event.target.value;
          if (Object.hasOwn(statuses, value)) setDraft({ ...draft, status: value as Input["status"] });
        }}>
          {Object.entries(statuses).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
        </select></label>
      </div>
      {Object.entries(textFields).map(([field, label]) => {
        const key = field as keyof typeof textFields;
        return <label key={key}>{label}<textarea maxLength={key === "contacts" ? 4000 : 8000} value={draft[key]}
          readOnly={!canEdit || busy} onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} /></label>;
      })}
      {canEdit && <button disabled={busy || conflict}>Сохранить карточку</button>}
    </form>}
    {id && base && <ClientNotes endpoint={`${endpoint}/notes`} canEdit={canEdit} />}
  </dialog>;
}

function ClientNotes({ endpoint, canEdit }: { endpoint: string; canEdit: boolean }) {
  const [page, setPage] = useState<Notes>();
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const receipt = useRef<{ body: string; key: string } | null>(null);

  async function load(after?: string) {
    setBusy(true);
    setError("");
    try {
      const next = await json<Notes>(after ? `${endpoint}?after=${encodeURIComponent(after)}` : endpoint);
      setPage((prior) => after && prior ? { ...next,
        items: [...new Map([...prior.items, ...next.items].map((item) => [item.id, item])).values()],
      } : next);
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = body.trim();
    if (!value || busy) return;
    if (receipt.current?.body !== value) receipt.current = { body: value, key: crypto.randomUUID() };
    setBusy(true);
    setError("");
    try {
      const item = await write<Note>(endpoint, { body: value }, "POST", { "Idempotency-Key": receipt.current.key });
      receipt.current = null;
      setBody("");
      if (page) setPage({ ...page, items: [item, ...page.items.filter((entry) => entry.id !== item.id)] });
      else await load();
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <section aria-label="История общения">
    <h3>История общения</h3>
    {error && <p role="alert">{error}</p>}
    {!page && <button type="button" disabled={busy} onClick={() => void load()}>Показать записи</button>}
    {page?.items.length ? <ul className={common.items}>{page.items.map((item) => <li key={item.id}>
      <time dateTime={item.created_at}>{formatDate.format(new Date(item.created_at))}</time>
      <p>{item.body}</p>
    </li>)}</ul> : page ? <p>Записей пока нет.</p> : null}
    {page?.next_cursor && <button type="button" disabled={busy}
      onClick={() => void load(page.next_cursor ?? undefined)}>Ещё записи</button>}
    {canEdit && <form className={common.editor} onSubmit={submit}>
      <label>Запись об общении <textarea required maxLength={8000} value={body} disabled={busy}
        onChange={(event) => setBody(event.target.value)} /></label>
      <button disabled={busy}>Добавить запись</button>
    </form>}
  </section>;
}
