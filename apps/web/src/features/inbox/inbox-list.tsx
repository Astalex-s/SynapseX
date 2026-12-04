"use client";

import { useEffect, useState, type FormEvent } from "react";
import { WorkspaceApiError, workspaceErrorMessage } from "../../shared/workspace-api";
import styles from "../../shared/record-list.module.css";
import { IconAction } from "../../shared/icon-action";
import { convertInboxItem, editInboxItem, getInboxItem, listInbox, type InboxItem } from "./api";

export function InboxList({ workspaceId, canEdit }: { workspaceId: string; canEdit: boolean }) {
  const [items, setItems] = useState<InboxItem[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [reload, setReload] = useState(0);
  const [edit, setEdit] = useState<{ item: InboxItem; body: string; conflict: boolean } | null>(null);
  const [saving, setSaving] = useState(false);
  const [editError, setEditError] = useState("");
  const [converting, setConverting] = useState<string | null>(null);
  const [conversion, setConversion] = useState<{ id: string; error?: string; archived?: boolean } | null>(null);

  useEffect(() => {
    const request = new AbortController();
    void listInbox(workspaceId, request.signal).then(({ items, next_cursor }) => {
      if (request.signal.aborted) return;
      setItems(items);
      setCursor(next_cursor ?? null);
    }).catch((error: unknown) => {
      if (!request.signal.aborted) setLoadError(workspaceErrorMessage(error));
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [workspaceId, reload]);

  async function loadMore() {
    if (!cursor || loading) return;
    setLoading(true);
    setLoadError("");
    try {
      const { items, next_cursor } = await listInbox(workspaceId, undefined, cursor);
      setItems((previous) => [...previous, ...items]);
      setCursor(next_cursor ?? null);
    } catch (error) {
      setLoadError(workspaceErrorMessage(error));
    } finally {
      setLoading(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!edit || edit.conflict || saving || !edit.body.trim()) return;
    setSaving(true);
    setEditError("");
    try {
      const item = await editInboxItem(edit.item, edit.body.trim());
      setItems((previous) => previous.map((entry) => entry.id === item.id ? item : entry));
      setEdit(null);
    } catch (error) {
      if (error instanceof WorkspaceApiError && error.status === 409) setEdit({ ...edit, conflict: true });
      setEditError(workspaceErrorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  async function refreshVersion() {
    if (!edit || saving) return;
    setSaving(true);
    try {
      const current = await getInboxItem(workspaceId, edit.item.id);
      setItems((previous) => previous.map((entry) => entry.id === current.id ? current : entry));
      // Keep the user's text. They can compare it with the current saved record.
      setEdit({ ...edit, item: current, conflict: false });
      setEditError("");
    } catch (error) {
      setEditError(workspaceErrorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  async function convert(item: InboxItem) {
    if (converting) return;
    setConverting(item.id);
    setConversion(null);
    try {
      const task = await convertInboxItem(item);
      setConversion({ id: item.id, archived: Boolean(task.archived_at) });
    } catch (error) {
      setConversion({ id: item.id, error: workspaceErrorMessage(error) });
    } finally {
      setConverting(null);
    }
  }

  return <>
    {loading && <p role="status">Загружаем входящие…</p>}
    {loadError && <>
      <p role="alert">{loadError}</p>
      <button type="button" disabled={loading} onClick={() => {
        setLoadError("");
        setLoading(true);
        setReload((count) => count + 1);
      }}>Обновить список</button>
    </>}
    {!loading && !loadError && items.length === 0 && <p>Во входящих пока пусто.</p>}
    <ul className={styles.items}>
      {items.map((item) => <li key={item.id}>
        <p>{item.kind === "link" && /^https?:\/\//i.test(item.body)
          ? <a href={item.body} target="_blank" rel="noreferrer">{item.body}</a>
          : item.body}</p>
        {edit?.item.id === item.id ? (
          <form onSubmit={save}>
            <label>{item.kind === "link" ? "Ссылка" : "Текст записи"} <textarea autoFocus value={edit.body} maxLength={500} required disabled={saving}
              onChange={(event) => setEdit({ ...edit, body: event.target.value })} /></label>
            {editError && <p role="alert">{editError}</p>}
            <div className={styles.actions}>
              <button disabled={saving || edit.conflict || !edit.body.trim()}>Сохранить</button>
              {edit.conflict && <button type="button" disabled={saving} onClick={refreshVersion}>Загрузить текущую версию</button>}
              <button type="button" disabled={saving} onClick={() => setEdit(null)}>Отмена</button>
            </div>
          </form>
        ) : canEdit && <div className={styles.actions}>
          <IconAction icon="edit" label="Изменить" disabled={edit !== null} onClick={() => {
            setEditError("");
            setEdit({ item, body: item.body, conflict: false });
          }} />
          <IconAction icon="child" label="Создать задачу" disabled={converting !== null} onClick={() => convert(item)} />
        </div>}
        {conversion?.id === item.id && (conversion.error ? <p role="alert">{conversion.error}</p> :
          <p role="status">{conversion.archived
            ? <>Задача находится в архиве раздела <a href="#tasks">Задачи</a>.</>
            : <>Задача создана. <a href="#today">Сегодня</a> · <a href="#tasks">Все задачи</a></>}</p>)}
      </li>)}
    </ul>
    {cursor && <button type="button" disabled={loading} onClick={loadMore}>Показать ещё</button>}
  </>;
}
