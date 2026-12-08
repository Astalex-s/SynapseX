"use client";

import type { components } from "@synapsex/api-client";
import { useEffect, useState, type FormEvent } from "react";
import styles from "../../shared/record-list.module.css";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";
import { TaskProjectPicker } from "./task-project-picker";

type Task = components["schemas"]["Task"];
type TaskDetails = components["schemas"]["TaskDetails"];
type TaskOptions = components["schemas"]["TaskOptions"];

export const priorities = { low: "Низкий", normal: "Обычный", high: "Высокий" } as const;

export function TaskEditor({ task, onCancel, onSaved }: {
  task: Task; onCancel: () => void; onSaved: (updated: Task) => void;
}) {
  const [base, setBase] = useState(task);
  const [title, setTitle] = useState(task.title);
  const [description, setDescription] = useState(task.description);
  const [priority, setPriority] = useState(task.priority);
  const [minutes, setMinutes] = useState(task.estimate_seconds == null ? "" : String(task.estimate_seconds / 60));
  const [startDate, setStartDate] = useState(task.start_date ?? "");
  const [parent, setParent] = useState(task.parent_id ?? "");
  const [projectChange, setProjectChange] = useState<string | null>();
  const [tags, setTags] = useState(task.tags.join(", "));
  const [options, setOptions] = useState<TaskOptions>({ items: [], next_cursor: null });
  const [optionsError, setOptionsError] = useState("");
  const [optionsBusy, setOptionsBusy] = useState(true);
  const [pending, setPending] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [error, setError] = useState("");
  const root = `/api/v1/workspaces/${task.workspace_id}/tasks`;
  const url = `${root}/${task.id}`;

  useEffect(() => {
    const request = new AbortController();
    void json<TaskOptions>(`${root}/options`, { signal: request.signal })
      .then(setOptions)
      .catch((failure: unknown) => {
        if (!request.signal.aborted) setOptionsError(workspaceErrorMessage(failure));
      }).finally(() => {
        if (!request.signal.aborted) setOptionsBusy(false);
      });
    return () => request.abort();
  }, [root]);

  async function moreOptions() {
    setOptionsBusy(true);
    setOptionsError("");
    try {
      const query = options.next_cursor ? `?after=${encodeURIComponent(options.next_cursor)}` : "";
      const next = await json<TaskOptions>(`${root}/options${query}`);
      setOptions({ items: [...options.items, ...next.items], next_cursor: next.next_cursor ?? null });
    } catch (failure) {
      setOptionsError(workspaceErrorMessage(failure));
    } finally {
      setOptionsBusy(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || conflict || !title.trim()) return;
    setPending(true);
    setError("");
    const body: TaskDetails = {
      title: title.trim(), description, priority, estimate_seconds: minutes ? Number(minutes) * 60 : null,
      start_date: startDate || null,
      parent_id: parent || null,
      project_id: projectChange,
      tags: tags.split(",").map((tag) => tag.trim()).filter(Boolean),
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
      {base.start_date && <p>Дата начала: {base.start_date}</p>}
      {base.tags.length > 0 && <p>Теги: {base.tags.join(", ")}</p>}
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
    <label>Дата начала <input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} disabled={pending} /></label>
    <label>Родительская задача <select value={parent} onChange={(event) => setParent(event.target.value)} disabled={pending || optionsBusy}>
      <option value="">Без родительской задачи</option>
      {parent && !options.items.some((item) => item.id === parent) && <option value={parent}>Текущая родительская задача</option>}
      {options.items.filter((item) => item.id !== task.id).map((item) =>
        <option key={item.id} value={item.id}>{item.title}</option>)}
    </select></label>
    {(options.next_cursor || optionsError) && <button type="button" disabled={optionsBusy || pending}
      onClick={moreOptions}>{optionsError ? "Повторить загрузку задач" : "Загрузить ещё задачи"}</button>}
    {optionsError && <p role="status">{optionsError}</p>}
    <TaskProjectPicker key={base.version} workspaceId={task.workspace_id} taskId={task.id}
      value={projectChange} disabled={pending} onChange={setProjectChange} />
    <label>Теги через запятую <input value={tags} onChange={(event) => setTags(event.target.value)} maxLength={339} disabled={pending} /></label>
    {error && <p role="alert">{error}</p>}
    <div className={styles.actions}>
      <button disabled={pending || conflict || !title.trim()}>Сохранить задачу</button>
      {conflict && <button type="button" disabled={pending} onClick={reload}>Загрузить текущую версию</button>}
      <button type="button" disabled={pending} onClick={onCancel}>Отмена</button>
    </div>
  </form>;
}
