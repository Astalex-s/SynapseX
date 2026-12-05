"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import styles from "../../shared/record-list.module.css";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";

type Session = components["schemas"]["FocusSession"];
type History = components["schemas"]["FocusHistory"];
type Corrections = components["schemas"]["FocusCorrectionPage"];
const formatDate = new Intl.DateTimeFormat("ru", { dateStyle: "medium", timeStyle: "short" });
const formatSeconds = new Intl.NumberFormat("ru", { maximumFractionDigits: 3 });

function duration(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  return `${minutes} мин ${formatSeconds.format(seconds % 60)} с`;
}

export function FocusHistory({ url, onChanged }: { url: string; onChanged: (session: Session) => void }) {
  const [selected, setSelected] = useState<string | null>(null);
  const history = useFocusPage<History>(`${url}/history`);
  const active = history.page?.items.find((session) => session.id === selected);

  function apply(updated: Session) {
    history.setPage((page) => page && { ...page,
      items: page.items.map((session) => session.id === updated.id ? updated : session),
    });
    onChanged(updated);
  }

  return <section aria-label="Завершённые сессии">
    <h3>Завершённые сессии</h3>
    {history.loading && <p role="status">Загружаем историю…</p>}
    {history.error && <div>
      <p role="alert">{history.error}</p>
      <button type="button" onClick={() => void history.load()}>Обновить историю</button>
    </div>}
    {!history.loading && !history.error && !history.page?.items.length && <p>Пока нет завершённых сессий.</p>}
    {history.page?.items.length ? <ul className={styles.items}>
      {history.page.items.map((session) => <li key={session.id}>
        <strong>{session.task_title ?? (session.kind === "focus" ? "Фокус" : "Перерыв")}</strong>
        <p><time dateTime={session.started_at}>{formatDate.format(new Date(session.started_at))}</time></p>
        <p>Фактическое время · {duration(session.corrected_seconds ?? session.elapsed_ms / 1000)}</p>
        <IconAction icon="edit" label="Скорректировать время" aria-expanded={selected === session.id}
          aria-controls={selected === session.id ? "focus-correction-editor" : undefined}
          onClick={() => setSelected(selected === session.id ? null : session.id)} />
        {active?.id === session.id && <CorrectionEditor key={session.id} url={`${url}/${encodeURIComponent(session.id)}`}
          session={active} onChanged={apply} />}
      </li>)}
    </ul> : null}
    {history.page?.next_cursor && <button type="button" disabled={history.loading}
      onClick={() => void history.load(history.page?.next_cursor ?? undefined)}>Ещё сессии</button>}
  </section>;
}

function CorrectionEditor({ url, session, onChanged }: {
  url: string; session: Session; onChanged: (session: Session) => void;
}) {
  const [seconds, setSeconds] = useState(String(session.corrected_seconds ?? Math.round(session.elapsed_ms / 1000)));
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const journal = useFocusPage<Corrections>(`${url}/corrections`);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || conflict) return;
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const current = await write<Session>(`${url}/corrections`, { seconds: Number(seconds) },
        "PATCH", { "If-Match": `"${session.version}"` });
      onChanged(current);
      setStatus("Время сохранено.");
      void journal.load();
    } catch (failure) {
      setConflict(failure instanceof WorkspaceApiError && failure.status === 409);
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function reload() {
    setBusy(true);
    setError("");
    try {
      // Adopt the fresh version while keeping the proposed correction in the input.
      onChanged(await json<Session>(url));
      setConflict(false);
      void journal.load();
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return <div id="focus-correction-editor">
    <p>По таймеру · {duration(session.elapsed_ms / 1000)}</p>
    <form className={styles.editor} onSubmit={save}>
      <label>Фактическое время, с <input type="number" min={0} max={86400} step={1} required disabled={busy}
        value={seconds} onChange={(event) => setSeconds(event.target.value)} /></label>
      {error && <p role="alert">{error}</p>}
      {status && <p role="status">{status}</p>}
      {conflict && <button type="button" disabled={busy} onClick={() => void reload()}>Загрузить текущую версию</button>}
      <button disabled={busy || conflict}>Сохранить время</button>
    </form>
    <h4>Журнал корректировок</h4>
    {journal.loading && <p role="status">Загружаем журнал…</p>}
    {journal.error && <div>
      <p role="alert">{journal.error}</p>
      <button type="button" onClick={() => void journal.load()}>Обновить журнал</button>
    </div>}
    {!journal.loading && !journal.error && !journal.page?.items.length && <p>Корректировок пока нет.</p>}
    {journal.page?.items.length ? <ul className={styles.items}>
      {journal.page.items.map((item) => <li key={item.version}>
        <time dateTime={item.changed_at}>{formatDate.format(new Date(item.changed_at))}</time>
        <p>{duration(item.previous_ms / 1000)} → {duration(item.corrected_seconds)}</p>
      </li>)}
    </ul> : null}
    {journal.page?.next_cursor && <button type="button" disabled={journal.loading}
      onClick={() => void journal.load(journal.page?.next_cursor ?? undefined)}>Ещё корректировки</button>}
  </div>;
}

function useFocusPage<Page extends { items: unknown[] }>(url: string) {
  const pending = useRef<AbortController | null>(null);
  const [page, setPage] = useState<Page>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const request = new AbortController();
    pending.current = request;
    void json<Page>(url, { signal: request.signal }).then((result) => {
      if (!request.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => pending.current?.abort();
  }, [url]);

  async function load(after?: string | number) {
    // A refresh after saving must supersede any older journal response in flight.
    pending.current?.abort();
    const request = new AbortController();
    pending.current = request;
    setLoading(true);
    setError("");
    try {
      const next = await json<Page>(
        after === undefined ? url : `${url}?after=${encodeURIComponent(after)}`, { signal: request.signal },
      );
      if (request.signal.aborted) return;
      setPage((prior) => after !== undefined && prior ? { ...next, items: [...prior.items, ...next.items] } : next);
    } catch (failure) {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    } finally {
      if (!request.signal.aborted) setLoading(false);
    }
  }

  return { page, setPage, loading, error, load };
}
