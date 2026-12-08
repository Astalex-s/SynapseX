"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import common from "../../shared/record-list.module.css";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";
import styles from "./notes.module.css";

type Article = components["schemas"]["Article"];
type Draft = components["schemas"]["ArticleInput"];
type Page = components["schemas"]["ArticlePage"];
type History = components["schemas"]["ArticleHistory"];
const categories = {
  identity: "Профиль", stack: "Технологии", portfolio: "Портфолио", platform: "Площадки",
  client_type: "Типы клиентов", proposal_rule: "Правила откликов", anti_pattern: "Антипаттерны",
  template: "Шаблоны", custom: "Другое",
} as const;
const initial: Draft = { title: "", body: "", category: "custom", tags: [] };

export function Articles({ workspaceId, canEdit }: { workspaceId: string; canEdit: boolean }) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/knowledge`;
  const [filter, setFilter] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState<Page>();
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string | null | undefined>();
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [saved, setSaved] = useState(false);
  const endpoint = `${url}?${filter}`;
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    request.current = controller;
    void json<Page>(endpoint, { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => request.current?.abort();
  }, [endpoint, revision]);

  function refresh() {
    request.current?.abort();
    setPage(undefined);
    setError("");
    setLoading(true);
    setRevision((value) => value + 1);
  }

  async function more(after: string) {
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    try {
      const params = new URLSearchParams(filter);
      params.set("after", after);
      const next = await json<Page>(`${url}?${params}`, { signal: controller.signal });
      if (!controller.signal.aborted) setPage((prior) => ({ ...next, items: [...(prior?.items ?? []), ...next.items] }));
    } catch (failure) {
      if (!controller.signal.aborted) setError(workspaceErrorMessage(failure));
    } finally { if (!controller.signal.aborted) setLoading(false); }
  }

  return <section aria-label="Карточки базы знаний">
    <form className={common.actions} onSubmit={(event) => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      const params = new URLSearchParams();
      if (search.trim()) params.set("query", search.trim());
      const category = String(data.get("category") ?? "");
      if (category) params.set("category", category);
      setFilter(params.toString());
      refresh();
    }}>
      <label>Поиск <input type="search" maxLength={100} value={search} onChange={(event) => setSearch(event.target.value)} /></label>
      <label>Категория <select name="category"><option value="">Все категории</option>
        {Object.entries(categories).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select></label>
      <button>Найти</button>
      {canEdit && <IconAction icon="add" label="Новая карточка" aria-haspopup="dialog"
        onClick={() => { setSaved(false); setSelected(null); }} />}
    </form>
    {saved && <p role="status">Карточка сохранена.</p>}
    {loading && <p role="status">Загружаем карточки…</p>}
    {error && <><p role="alert">{error}</p><button type="button" onClick={refresh}>Повторить</button></>}
    {!loading && !error && page?.items.length === 0 && <p>Карточки не найдены.</p>}
    <ul className={common.items}>{page?.items.map((article) => <li key={article.id}>
      <button type="button" className={styles.noteTitle} aria-haspopup="dialog" onClick={() => {
        setSaved(false);
        setSelected(article.id);
      }}>{article.title}</button>
      <span className={styles.metadata}>{categories[article.category]}{article.tags.length > 0 && ` · ${article.tags.join(", ")}`}</span>
    </li>)}</ul>
    {page?.next_cursor && !error && <button type="button" disabled={loading}
      onClick={() => page.next_cursor && void more(page.next_cursor)}>Ещё карточки</button>}
    {selected !== undefined && <ArticleDialog url={url} id={selected} canEdit={canEdit}
      onClose={() => setSelected(undefined)} onSave={() => { setSelected(undefined); setSaved(true); refresh(); }} />}
  </section>;
}

export function ArticleDialog({ url, id, canEdit, onClose, onSave }: {
  url: string; id: string | null; canEdit: boolean; onClose: () => void; onSave: () => void;
}) {
  const endpoint = id ? `${url}/${encodeURIComponent(id)}` : url;
  const [base, setBase] = useState<Article>();
  const [draft, setDraft] = useState<Draft>(initial);
  const [tags, setTags] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(Boolean(id));
  const [conflict, setConflict] = useState(false);
  const [history, setHistory] = useState<History>();
  const [historyError, setHistoryError] = useState("");
  const [historyBusy, setHistoryBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const creation = useRef<{ payload: string; key: string } | null>(null);

  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);

  useEffect(() => {
    if (!id) return;
    const request = new AbortController();
    void json<Article>(endpoint, { signal: request.signal }).then((current) => {
      if (request.signal.aborted) return;
      setBase(current);
      setDraft(fields(current));
      setTags(current.tags.join(", "));
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => { if (!request.signal.aborted) setBusy(false); });
    return () => request.abort();
  }, [id, endpoint]);

  function fields({ title, body, category }: Article): Draft {
    return { title, body, category };
  }

  async function reload() {
    setBusy(true);
    try {
      const latest = await json<Article>(endpoint);
      // Adopt newer untouched values without discarding changes the user typed.
      const edits = base ? Object.fromEntries(Object.entries(draft)
        .filter(([name, value]) => value !== fields(base)[name as keyof Draft])) : {};
      setDraft({ ...fields(latest), ...edits });
      if (!base || tags === base.tags.join(", ")) setTags(latest.tags.join(", "));
      setBase(latest);
      setError("");
      setConflict(false);
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canEdit || busy || conflict || !draft.title.trim()) return;
    const payload = { ...draft, title: draft.title.trim(), tags: tags.split(",").map((tag) => tag.trim()).filter(Boolean) };
    const fingerprint = JSON.stringify(payload);
    if (!id && creation.current?.payload !== fingerprint) creation.current = { payload: fingerprint, key: crypto.randomUUID() };
    setError("");
    setBusy(true);
    try {
      await write<Article>(endpoint, payload, id ? "PATCH" : "POST", id
        ? { "If-Match": `"${base?.version}"` } : { "Idempotency-Key": creation.current?.key ?? "" });
      onSave();
    } catch (failure) {
      setConflict(Boolean(id) && failure instanceof WorkspaceApiError && failure.status === 409);
      setError(workspaceErrorMessage(failure));
    } finally { setBusy(false); }
  }

  async function loadHistory(after?: number) {
    setHistoryBusy(true);
    setHistoryError("");
    try {
      const result = await json<History>(`${endpoint}/versions${after ? `?after=${after}` : ""}`);
      setHistory((prior) => after && prior ? { ...result, items: [...prior.items, ...result.items] } : result);
    } catch (failure) { setHistoryError(workspaceErrorMessage(failure)); }
    finally { setHistoryBusy(false); }
  }

  return <dialog ref={dialog} aria-labelledby="article-title" onCancel={(event) => {
    event.preventDefault();
    if (!busy) onClose();
  }}>
    <div className={styles.header}>
      <h2 id="article-title">{id ? "Карточка базы знаний" : "Новая карточка"}</h2>
      <IconAction icon="close" label="Закрыть карточку" disabled={busy} onClick={onClose} />
    </div>
    {busy && id && !base && <p role="status">Загружаем карточку…</p>}
    {error && <p role="alert">{error}</p>}
    {(conflict || (id && !base && error)) && <button type="button" disabled={busy}
      onClick={() => void reload()}>Загрузить текущую версию</button>}
    {(!id || base) && (canEdit ? <form className={`${common.editor} ${styles.editor}`} onSubmit={save}>
      <label>Название <input required maxLength={200} disabled={busy} value={draft.title}
        onChange={(event) => setDraft({ ...draft, title: event.target.value })} /></label>
      <label>Категория <select value={draft.category} disabled={busy} onChange={(event) =>
        setDraft({ ...draft, category: event.target.value as Draft["category"] })}>
        {Object.entries(categories).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select></label>
      <label>Теги через запятую <input maxLength={339} disabled={busy} value={tags}
        onChange={(event) => setTags(event.target.value)} /></label>
      <label>Текст карточки <textarea rows={9} maxLength={50000} disabled={busy} value={draft.body}
        onChange={(event) => setDraft({ ...draft, body: event.target.value })} /></label>
      <button disabled={busy || conflict || !draft.title.trim()}>Сохранить карточку</button>
    </form> : <><h3>{draft.title}</h3><p className={styles.preview}>{draft.body}</p></>)}
    {base && <section aria-label="История версий">
      {!history && <button type="button" disabled={historyBusy} onClick={() => void loadHistory()}>История версий</button>}
      {historyError && <p role="alert">{historyError}</p>}
      {history?.items.map((version) => <details key={version.version}>
        <summary>Версия {version.version} · {version.title}</summary>
        <p>{categories[version.category]} · {version.tags.join(", ")}</p>
        <p className={styles.preview}>{version.body}</p>
      </details>)}
      {history?.next_cursor && <button type="button" disabled={historyBusy}
        onClick={() => void loadHistory(history.next_cursor ?? undefined)}>Ещё версии</button>}
    </section>}
  </dialog>;
}
