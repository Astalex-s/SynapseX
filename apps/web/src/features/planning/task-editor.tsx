"use client";

import type { components } from "@synapsex/api-client";
import { useState, type FormEvent } from "react";
import styles from "../../shared/record-list.module.css";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";

type Task = components["schemas"]["Task"];
type TaskDetails = components["schemas"]["TaskDetails"];

export const priorities = { low: "Низкий", normal: "Обычный", high: "Высокий" } as const;

export function TaskEditor({ task, onCancel, onSaved }: {
  task: Task; onCancel: () => void; onSaved: (updated: Task) => void;
}) {
  const [base, setBase] = useState(task);
  const [title, setTitle] = useState(task.title);
  const [description, setDescription] = useState(task.description);
  const [priority, setPriority] = useState(task.priority);
  const [minutes, setMinutes] = useState(task.estimate_seconds == null ? "" : String(task.estimate_seconds / 60));
  const [pending, setPending] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [error, setError] = useState("");
  const url = `/api/v1/workspaces/${task.workspace_id}/tasks/${task.id}`;

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || conflict || !title.trim()) return;
    setPending(true);
    setError("");
    const body: TaskDetails = {
      title: title.trim(), description, priority, estimate_seconds: minutes ? Number(minutes) * 60 : null,
    };
    try {
      const saved = await write<Task>(`${url}/details`, body, "PATCH", { "If-Match": `"${base.version}"` });
      onSaved(saved);
    } catch (failure) {
      setConflict(failure instanceof WorkspaceApiError && failure.status === 409);
      setError(workspaceErrorMessage(failure));
    } finally {
      setPending(false);
    }
  }

  async function reload() {
    setPending(true);
    try {
      // Adopt the new version without overwriting the fields the user is editing.
      setBase(await json<Task>(url));
      setConflict(false);
      setError("");
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setPending(false);
    }
  }

  return <form onSubmit={save} className={styles.editor}>
    {base.version !== task.version && <details open>
      <summary>Текущая версия в базе</summary>
      <p>{base.title}</p>
      {base.description && <p>{base.description}</p>}
      <p>Приоритет: {priorities[base.priority]}. Оценка: {base.estimate_seconds == null ? "—" : `${base.estimate_seconds / 60} мин.`}</p>
    </details>}
    <label>Заголовок <input required autoFocus value={title} onChange={(event) => setTitle(event.target.value)} maxLength={200} disabled={pending} /></label>
    <label>Описание <textarea value={description} onChange={(event) => setDescription(event.target.value)} maxLength={5000} disabled={pending} /></label>
    <label>Приоритет <select value={priority} disabled={pending} onChange={(event) => {
      const value = event.target.value;
      if (value === "low" || value === "normal" || value === "high") setPriority(value);
    }}>
      {(Object.entries(priorities)).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
    </select></label>
    <label>Оценка в минутах <input type="number" step={1} min={1} max={599940} value={minutes} onChange={(event) => setMinutes(event.target.value)} disabled={pending} /></label>
    {error && <p role="alert">{error}</p>}
    <div className={styles.actions}>
      <button disabled={pending || conflict || !title.trim()}>Сохранить задачу</button>
      {conflict && <button type="button" disabled={pending} onClick={reload}>Загрузить текущую версию</button>}
      <button type="button" disabled={pending} onClick={onCancel}>Отмена</button>
    </div>
  </form>;
}
