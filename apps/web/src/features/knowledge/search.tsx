"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import common from "../../shared/record-list.module.css";
import { json, workspaceErrorMessage } from "../../shared/workspace-api";
import { ArticleDialog } from "./articles";
import { NoteDialog } from "./notes";
import styles from "./notes.module.css";

type SearchPage = components["schemas"]["SearchPage"];
type Hit = components["schemas"]["SearchHit"];

export function KnowledgeSearch({ workspaceId, canEdit }: { workspaceId: string; canEdit: boolean }) {
  const root = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}`;
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [page, setPage] = useState<SearchPage>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<Hit>();
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  async function search(term: string, cursor?: SearchPage["next_cursor"]) {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setSubmitted(term);
    setBusy(true);
    setError("");
    if (!cursor) setPage(undefined);
    const params = new URLSearchParams({ query: term });
    if (cursor) {
      params.set("after_id", cursor.id);
      params.set("after_kind", cursor.kind);
    }
    try {
      const result = await json<SearchPage>(`${root}/search?${params}`, { signal: controller.signal });
      if (!controller.signal.aborted) setPage((prior) => cursor && prior
        ? { ...result, items: [...prior.items, ...result.items] } : result);
    } catch (failure) {
      if (!controller.signal.aborted) setError(workspaceErrorMessage(failure));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (query.trim()) void search(query.trim());
  }

  function close() { setSelected(undefined); }
  function saved() {
    close();
    void search(submitted);
  }

  return <section aria-label="Поиск по базе знаний">
    <form className={common.actions} onSubmit={submit}>
      <label>Поиск по заметкам и карточкам <input type="search" value={query} maxLength={100}
        onChange={(event) => setQuery(event.target.value)} /></label>
      <button disabled={!query.trim()}>Найти материалы</button>
    </form>
    {busy && <p role="status">Ищем материалы…</p>}
    {error && <><p role="alert">{error}</p><button disabled={busy} type="button"
      onClick={() => void search(submitted, page?.next_cursor)}>Повторить поиск</button></>}
    {!busy && !error && page?.items.length === 0 && <p>Материалы не найдены.</p>}
    <ul className={common.items}>{page?.items.map((hit) => <li key={`${hit.kind}:${hit.id}`}>
      <button type="button" className={styles.noteTitle} aria-haspopup="dialog"
        onClick={() => setSelected(hit)}>{hit.title}</button>
      <span className={styles.metadata}>{hit.kind === "note" ? "Заметка" : "Карточка"}</span>
    </li>)}</ul>
    {page?.next_cursor && !error && <button type="button" disabled={busy}
      onClick={() => void search(submitted, page.next_cursor)}>Ещё результаты</button>}
    {selected?.kind === "note" && <NoteDialog url={`${root}/notes`} id={selected.id} canEdit={canEdit}
      onClose={close} onSaved={saved} />}
    {selected?.kind === "article" && <ArticleDialog url={`${root}/knowledge`} id={selected.id} canEdit={canEdit}
      onClose={close} onSave={saved} />}
  </section>;
}
