"use client";

import { useState } from "react";
import type { components } from "@synapsex/api-client";
import styles from "../../shared/record-list.module.css";
import { workspaceErrorMessage, write } from "../../shared/workspace-api";

type Draft = components["schemas"]["PortfolioDraft"];

export function PortfolioEditor({ url, initial, completed }: { url: string; initial: Draft; completed: boolean }) {
  const [saved, setSaved] = useState(initial);
  const [title, setTitle] = useState(initial.title);
  const [body, setBody] = useState(initial.body);
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const changed = title !== saved.title || body !== saved.body;

  async function act(action: "save" | "publish" | "unpublish") {
    if (busy) return;
    setBusy(true);
    setError("");
    setStatus("");
    const header = { "If-Match": `"${saved.version ?? 1}"` };
    try {
      if (action === "save") {
        const content = { title: title.trim(), body };
        const version = await write<number>(`${url}/portfolio-draft`, content, "PATCH", header);
        setSaved({ ...saved, ...content, version });
        setTitle(content.title);
        setStatus("Черновик сохранён.");
      } else if (action === "publish") {
        const result = await write<components["schemas"]["CasePublication"]>(
          `${url}/portfolio-publication`, { reviewed: true }, "POST", header,
        );
        setSaved({ ...saved, publication_id: result.id });
        setStatus("Кейс опубликован.");
      } else {
        await write<null>(`${url}/portfolio-publication`, undefined, "PUT");
        setSaved({ ...saved, publication_id: null });
        setStatus("Кейс снят с публикации.");
      }
      setReviewed(false);
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <section aria-label="Черновик кейса">
    <h3>{saved.title}</h3>
    <form className={styles.editor} onSubmit={(event) => { event.preventDefault(); void act("save"); }}>
      <label>Публичное название <input value={title} maxLength={200} required disabled={busy}
        onChange={(event) => { setTitle(event.target.value); setReviewed(false); }} /></label>
      <label>Текст кейса <textarea value={body} maxLength={20000} rows={8} disabled={busy}
        onChange={(event) => { setBody(event.target.value); setReviewed(false); }} /></label>
      <button disabled={busy || !changed || !title.trim()}>Сохранить черновик</button>
    </form>
    <details><summary>Предпросмотр публикации</summary>
      <h4 style={{ overflowWrap: "anywhere" }}>{saved.title}</h4>
      <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{saved.body}</p>
    </details>
    <label><input type="checkbox" checked={reviewed} disabled={busy || changed || !completed || !saved.body.trim()}
      onChange={(event) => setReviewed(event.target.checked)} /> Я проверил текст и удалил конфиденциальные данные</label>
    <div className={styles.actions}>
      <button type="button" disabled={busy || changed || !reviewed || !completed || !saved.body.trim()}
        onClick={() => void act("publish")}>Опубликовать кейс</button>
      {saved.publication_id && <>
        <a href={`/portfolio/${saved.publication_id}`} target="_blank" rel="noreferrer">Публичная ссылка</a>
        <button type="button" disabled={busy} onClick={() => void act("unpublish")}>Снять с публикации</button>
      </>}
    </div>
    {status && <p role="status">{status}</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
