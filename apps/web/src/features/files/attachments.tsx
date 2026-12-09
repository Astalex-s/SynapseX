"use client";

import { useState } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import common from "../../shared/record-list.module.css";
import { json, workspaceErrorMessage, write } from "../../shared/workspace-api";

type Page = components["schemas"]["FilePage"];
type Kind = "note" | "order" | "project";

export function Attachments({ root, kind, id, canEdit }: {
  root: string; kind: Kind; id: string; canEdit: boolean;
}) {
  const files = `${root}/files`;
  const url = `${files}/links/${kind}/${encodeURIComponent(id)}`;
  const [page, setPage] = useState<Page>();
  const [candidates, setCandidates] = useState<Page>();
  const [choice, setChoice] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function load(picker: boolean, after?: string) {
    setBusy(true);
    setError("");
    try {
      const params = new URLSearchParams(picker ? { attachable: "true" } : {});
      if (after) params.set("after", after);
      const next = await json<Page>(`${picker ? files : url}?${params}`);
      const save = picker ? setCandidates : setPage;
      save((prior) => after && prior ? { ...next, items: [...prior.items, ...next.items] } : next);
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function change(fileId: string, linked: boolean) {
    setBusy(true);
    setError("");
    try {
      await write<null>(`${url}/${encodeURIComponent(fileId)}`, { linked }, "PUT");
      setChoice("");
      await load(false);
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <details onToggle={(event) => {
    if (event.currentTarget.open && !busy) {
      setCandidates(undefined);
      setChoice("");
      void load(false);
    }
  }}>
    <summary>Вложения</summary>
    {busy && <p role="status">Обновляем вложения…</p>}
    {error && <><p role="alert">{error}</p><button type="button" disabled={busy}
      onClick={() => void load(false)}>Обновить вложения</button></>}
    {page?.items.length === 0 && !busy && !error && <p>Вложений пока нет.</p>}
    <ul className={common.items}>{page?.items.map((file) => <li key={file.id}>
      <a style={{ overflowWrap: "anywhere" }} href={`${files}/${encodeURIComponent(file.id)}/content`}
        download={file.name}>{file.name}</a>
      {canEdit && <IconAction icon="close" label={`Отвязать «${file.name}»`} disabled={busy}
        onClick={() => void change(file.id, false)} />}
    </li>)}</ul>
    {page?.next_cursor && <button type="button" disabled={busy}
      onClick={() => page.next_cursor && void load(false, page.next_cursor)}>Ещё вложения</button>}
    {canEdit && page && !candidates && <button type="button" disabled={busy}
      onClick={() => void load(true)}>Выбрать проверенный файл</button>}
    {canEdit && candidates && <div className={common.editor}>
      <label>Проверенный файл <select value={choice} disabled={busy}
        onChange={(event) => setChoice(event.target.value)}>
        <option value="">Выберите файл</option>
        {candidates.items.filter((file) => !page?.items.some((entry) => entry.id === file.id))
          .map((file) => <option key={file.id} value={file.id}>{file.name}</option>)}
      </select></label>
      {candidates.next_cursor && <button type="button" disabled={busy}
        onClick={() => candidates.next_cursor && void load(true, candidates.next_cursor)}>Ещё файлы</button>}
      <button type="button" disabled={busy || !choice} onClick={() => void change(choice, true)}>Прикрепить</button>
    </div>}
  </details>;
}
