"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { json, workspaceErrorMessage } from "../../shared/workspace-api";
import common from "../../shared/record-list.module.css";
import styles from "./notes.module.css";

type FilePage = components["schemas"]["FilePage"];
const MAX_FILE_BYTES = 25 * 1024 * 1024;

export function WorkspaceFiles({ workspaceId, canEdit }: { workspaceId: string; canEdit: boolean }) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/files`;
  const [page, setPage] = useState<FilePage>();
  const [file, setFile] = useState<File>();
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const attempt = useRef<{ file: File; key: string } | null>(null);

  useEffect(() => {
    const request = new AbortController();
    void json<FilePage>(url, { signal: request.signal }).then((result) => {
      if (!request.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [url, revision]);

  async function more(after: string) {
    setLoading(true);
    setError("");
    try {
      const next = await json<FilePage>(`${url}?after=${encodeURIComponent(after)}`);
      setPage((prior) => ({ ...next, items: [...(prior?.items ?? []), ...next.items] }));
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setLoading(false); }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || busy) return;
    if (file.size === 0 || file.size > MAX_FILE_BYTES) {
      setError("Выберите непустой файл размером до 25 МБ.");
      return;
    }
    if (attempt.current?.file !== file) attempt.current = { file, key: crypto.randomUUID() };
    const form = event.currentTarget;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const session = await json<components["schemas"]["SessionInfo"]>("/api/v1/session");
      await json<components["schemas"]["QuarantinedFile"]>(url, {
        method: "POST", body: file, headers: { "Content-Type": "application/octet-stream",
          "X-File-Name": encodeURIComponent(file.name),
          "X-CSRF-Token": session.csrf_token, "Idempotency-Key": attempt.current.key },
      });
      form.reset();
      setFile(undefined);
      setMessage("Файл помещён в карантин.");
      refresh();
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  function refresh() {
    setError("");
    setLoading(true);
    setRevision((value) => value + 1);
  }

  return <section aria-label="Файлы">
    {canEdit && <form className={common.editor} onSubmit={upload}>
      <label>Файл <input type="file" accept=".pdf,.docx,.txt,.md,.png,.jpg,.jpeg,.webp" disabled={busy}
        onChange={(event) => setFile(event.target.files?.[0])} /></label>
      <button disabled={!file || busy || loading}>Загрузить в карантин</button>
    </form>}
    {message && <p role="status">{message}</p>}
    {loading && <p role="status">Загружаем список файлов…</p>}
    {error && <><p role="alert">{error}</p><button disabled={busy || loading} type="button" onClick={refresh}>Обновить список</button></>}
    {!loading && !error && page?.items.length === 0 && <p>Файлов пока нет.</p>}
    <ul className={common.items}>{page?.items.map((item) => <li key={item.id}>
      <strong className={styles.preview}>{item.name}</strong>
      <span className={styles.metadata}>{item.size.toLocaleString("ru")} Б · В карантине</span>
    </li>)}</ul>
    {page?.next_cursor && !error && <button type="button" disabled={busy || loading}
      onClick={() => page.next_cursor && void more(page.next_cursor)}>Ещё файлы</button>}
  </section>;
}
