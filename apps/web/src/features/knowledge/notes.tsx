"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import common from "../../shared/record-list.module.css";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";
import styles from "./notes.module.css";
import { Articles } from "./articles";

type Note = components["schemas"]["Note"];
type NotePage = components["schemas"]["NotePage"];
type Draft = components["schemas"]["WorkspaceNoteInput"];
const statuses = { active: "Активные", completed: "Завершённые", archived: "Архив" } as const;
const priorities = { low: "Низкий", normal: "Обычный", high: "Высокий" } as const;
const empty: Draft = { title: "", body: "", status: "active", priority: "normal", pinned: false, due_date: null };

function NoteBody({ body }: { body: string }) {
  // React escapes every text node. The supported formatting never creates HTML or URL attributes.
  return <div className={styles.preview}>{body.split(/\n{2,}/).filter(Boolean).map((paragraph, index) =>
    <p key={index}>{paragraph.split(/(\*\*[^*\n]+\*\*|_[^_\n]+_)/g).map((span, position) => {
      if (position % 2 === 0) return span;
      return span.startsWith("**") ? <strong key={position}>{span.slice(2, -2)}</strong>
        : <em key={position}>{span.slice(1, -1)}</em>;
    })}</p>)}</div>;
}

export function WorkspaceNotes({ workspaceId, canEdit }: { workspaceId: string; canEdit: boolean }) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/notes`;
  const [status, setStatus] = useState<keyof typeof statuses>("active");
  const [articles, setArticles] = useState(false);
  return <>
    <div className={common.actions} role="group" aria-label="Материалы">
      <button type="button" aria-pressed={!articles} onClick={() => setArticles(false)}>Заметки</button>
      <button type="button" aria-pressed={articles} onClick={() => setArticles(true)}>Карточки</button>
    </div>
    {articles ? <Articles workspaceId={workspaceId} canEdit={canEdit} /> : <>
    <div className={common.actions} role="group" aria-label="Статус заметок">
      {Object.entries(statuses).map(([key, label]) => <button key={key} type="button"
        aria-pressed={status === key} onClick={() => setStatus(key as keyof typeof statuses)}>{label}</button>)}
    </div>
    <NotesList key={status} url={url} status={status} canEdit={canEdit} />
    </>}
  </>;
}

function NotesList({ url, status, canEdit }: { url: string; status: keyof typeof statuses; canEdit: boolean }) {
  const [page, setPage] = useState<NotePage>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState<string | null>();
  const [message, setMessage] = useState("");
  const endpoint = `${url}?status=${status}`;
  const trigger = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    const request = new AbortController();
    void json<NotePage>(endpoint, { signal: request.signal }).then((result) => {
      if (!request.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [endpoint, revision]);

  function reload() {
    setError("");
    setLoading(true);
    setRevision((value) => value + 1);
  }

  async function more(after: string) {
    setLoading(true);
    try {
      const next = await json<NotePage>(`${endpoint}&after=${encodeURIComponent(after)}`);
      setPage((prior) => ({ ...next, items: [...(prior?.items ?? []), ...next.items] }));
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setLoading(false);
    }
  }

  function close() {
    setSelected(undefined);
    requestAnimationFrame(() => trigger.current?.focus());
  }

  return <section aria-label="Заметки">
    {canEdit && <IconAction icon="add" label="Новая заметка" aria-haspopup="dialog" onClick={(event) => {
      trigger.current = event.currentTarget;
      setMessage("");
      setSelected(null);
    }} />}
    {message && <p role="status">{message}</p>}
    {loading && <p role="status">Загружаем заметки…</p>}
    {error && <><p role="alert">{error}</p><button disabled={loading} type="button" onClick={reload}>Обновить список</button></>}
    {!loading && !error && page?.items.length === 0 && <p>Заметок пока нет.</p>}
    {Boolean(page?.items.length) && <ul className={common.items}>{page?.items.map((item) => <li key={item.id}>
      <button type="button" aria-haspopup="dialog" className={styles.noteTitle} onClick={(event) => {
        trigger.current = event.currentTarget;
        setMessage("");
        setSelected(item.id);
      }}>{item.title}</button>
      <span className={styles.metadata}>
        {item.pinned && "Закреплена · "}{priorities[item.priority]} приоритет
        {item.due_date && <> · <time dateTime={item.due_date}>{item.due_date}</time></>}
      </span>
    </li>)}</ul>}
    {page?.next_cursor && !error && <button type="button" disabled={loading}
      onClick={() => page.next_cursor && void more(page.next_cursor)}>Ещё заметки</button>}
    {selected !== undefined && <NoteDialog url={url} id={selected} canEdit={canEdit} onClose={close}
      onSaved={() => { close(); setMessage("Заметка сохранена."); reload(); }} />}
  </section>;
}

function fields(note: Note): Draft {
  const { title, body, status, priority, pinned, due_date } = note;
  return { title, body, status, priority, pinned, due_date };
}

function NoteDialog({ url, id, canEdit, onClose, onSaved }: {
  url: string; id: string | null; canEdit: boolean; onClose: () => void; onSaved: () => void;
}) {
  const [base, setBase] = useState<Note>();
  const [draft, setDraft] = useState<Draft>(empty);
  const [busy, setBusy] = useState(Boolean(id));
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [preview, setPreview] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const creation = useRef<{ payload: string; key: string } | null>(null);
  const endpoint = id ? `${url}/${encodeURIComponent(id)}` : url;

  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);

  useEffect(() => {
    if (!id) return;
    const request = new AbortController();
    void json<Note>(endpoint, { signal: request.signal }).then((note) => {
      if (request.signal.aborted) return;
      setBase(note);
      setDraft(fields(note));
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => { if (!request.signal.aborted) setBusy(false); });
    return () => request.abort();
  }, [endpoint, id]);

  async function reload() {
    setBusy(true);
    try {
      const latest = await json<Note>(endpoint);
      // Apply only fields changed in the draft over the latest server version.
      const changes = base ? Object.fromEntries(Object.entries(draft)
        .filter(([key, value]) => value !== fields(base)[key as keyof Draft])) : {};
      setDraft({ ...fields(latest), ...changes });
      setBase(latest);
      setConflict(false);
      setError("");
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally { setBusy(false); }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canEdit || busy || conflict || !draft.title.trim()) return;
    const payload = { ...draft, title: draft.title.trim() };
    const fingerprint = JSON.stringify(payload);
    if (!id && creation.current?.payload !== fingerprint) creation.current = { payload: fingerprint, key: crypto.randomUUID() };
    setBusy(true);
    setError("");
    try {
      await write<Note>(endpoint, payload, id ? "PATCH" : "POST", id
        ? { "If-Match": `"${base?.version}"` } : { "Idempotency-Key": creation.current?.key ?? "" });
      onSaved();
    } catch (failure) {
      setConflict(Boolean(id) && failure instanceof WorkspaceApiError && failure.status === 409);
      setError(workspaceErrorMessage(failure));
    } finally { setBusy(false); }
  }

  function format(marker: "**" | "_") {
    const node = textarea.current;
    if (!node) return;
    const { selectionStart: start, selectionEnd: end } = node;
    const body = draft.body.slice(0, start) + marker + draft.body.slice(start, end) + marker + draft.body.slice(end);
    if (body.length > 20000) return;
    setDraft({ ...draft, body });
    requestAnimationFrame(() => {
      node.focus();
      node.setSelectionRange(start + marker.length, end + marker.length);
    });
  }

  return <dialog ref={dialog} aria-labelledby="note-heading" onCancel={(event) => {
    event.preventDefault();
    if (!busy) onClose();
  }}>
    <div className={styles.header}>
      <h2 id="note-heading">{id ? "Заметка" : "Новая заметка"}</h2>
      <IconAction icon="close" label="Закрыть заметку" disabled={busy} onClick={onClose} />
    </div>
    {busy && id && !base && <p role="status">Загружаем заметку…</p>}
    {error && <p role="alert">{error}</p>}
    {(conflict || (id && !base && error)) && <button type="button" disabled={busy}
      onClick={() => void reload()}>Загрузить текущую версию</button>}
    {(!id || base) && (canEdit ? <form className={`${common.editor} ${styles.editor}`} onSubmit={save}>
      <label>Название <input required maxLength={200} disabled={busy} value={draft.title}
        onChange={(event) => setDraft({ ...draft, title: event.target.value })} /></label>
      <div className={common.actions} aria-label="Форматирование" role="group">
        {!preview && <><button type="button" aria-label="Полужирный" disabled={busy} onClick={() => format("**")}><strong>B</strong></button>
          <button type="button" aria-label="Курсив" disabled={busy} onClick={() => format("_")}><em>I</em></button></>}
        <button type="button" aria-pressed={preview} onClick={() => setPreview(!preview)}>Предпросмотр</button>
      </div>
      {preview ? <NoteBody body={draft.body} /> : <label>Текст заметки <textarea ref={textarea} rows={8}
        maxLength={20000} disabled={busy} value={draft.body}
        onChange={(event) => setDraft({ ...draft, body: event.target.value })} /></label>}
      <label>Срок <input type="date" disabled={busy} value={draft.due_date ?? ""}
        onChange={(event) => setDraft({ ...draft, due_date: event.target.value || null })} /></label>
      <label>Приоритет <select disabled={busy} value={draft.priority} onChange={(event) =>
        setDraft({ ...draft, priority: event.target.value as keyof typeof priorities })}>
        {Object.entries(priorities).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
      </select></label>
      <label>Статус <select disabled={busy} value={draft.status} onChange={(event) =>
        setDraft({ ...draft, status: event.target.value as keyof typeof statuses })}>
        {Object.entries(statuses).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
      </select></label>
      <label className={styles.pin}><input type="checkbox" disabled={busy} checked={draft.pinned}
        onChange={(event) => setDraft({ ...draft, pinned: event.target.checked })} /> Закрепить</label>
      <button disabled={busy || conflict || !draft.title.trim()}>Сохранить заметку</button>
    </form> : <><h3>{draft.title}</h3><NoteBody body={draft.body} /></>)}
  </dialog>;
}
