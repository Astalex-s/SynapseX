"use client";

import type { components } from "@synapsex/api-client";
import { useEffect, useState, type FormEvent } from "react";
import { workspaceErrorMessage, json, write } from "../../shared/workspace-api";
import styles from "../../shared/record-list.module.css";
import { priorities, TaskEditor } from "./task-editor";

type Task = components["schemas"]["Task"];
type TaskPage = components["schemas"]["TaskPage"];
type TaskChange = components["schemas"]["TaskChange"];
type Priority = Task["priority"];
const groups = ["Просрочено", "На сегодня", "Без срока"] as const;

function localDay() {
  const parts = new Intl.DateTimeFormat("en", { year: "numeric", month: "2-digit", day: "2-digit" })
    .formatToParts(new Date());
  return ["year", "month", "day"].map((kind) => parts.find((part) => part.type === kind)?.value).join("-");
}

function groupTask(task: Task, day: string) {
  if (task.due_date && task.due_date < day) return groups[0];
  if (task.start_date || task.due_date) return groups[1];
  return groups[2];
}

function TaskRow({ task, change, disabled, onSaved }: {
  task: Task; change: ((changes: TaskChange) => void) | null; disabled: boolean; onSaved: (task: Task) => void;
}) {
  const [date, setDate] = useState(task.due_date ?? "");
  const [scheduling, setScheduling] = useState(false);
  const [editing, setEditing] = useState(false);

  function schedule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    change?.({ status: task.status, due_date: date || null });
  }

  return <li>
    <p>{task.title} {task.status === "completed" && <span>· Выполнена</span>}</p>
    <p>{priorities[task.priority]} приоритет{task.estimate_seconds != null && ` · ${task.estimate_seconds / 60} мин.`}</p>
    {task.due_date && <time dateTime={task.due_date}>{task.due_date}</time>}
    {task.start_date && <p>Начало: <time dateTime={task.start_date}>{task.start_date}</time></p>}
    {task.parent_title && <p>Родительская задача: {task.parent_title}</p>}
    {task.tags.length > 0 && <p>Теги: {task.tags.join(", ")}</p>}
    {task.source_inbox_id && <details><summary>Источник</summary>
      {task.source_url && /^https?:\/\//i.test(task.source_url)
        ? <p><a href={task.source_url} target="_blank" rel="noreferrer">{task.source_url}</a></p>
        : <p>{task.source_text}</p>}
    </details>}
    {editing && <TaskEditor task={task} onCancel={() => setEditing(false)} onSaved={(saved) => {
      setEditing(false);
      onSaved(saved);
    }} />}
    {change && !editing && <div className={styles.actions}>
      <button type="button" disabled={disabled} onClick={() => { setScheduling(false); setEditing(true); }}>Изменить задачу</button>
      <button type="button" disabled={disabled} onClick={() => change({
        status: task.status === "open" ? "completed" : "open", due_date: task.due_date ?? null,
      })}>{task.status === "open" ? "Завершить" : "Вернуть в работу"}</button>
      <button type="button" disabled={disabled} aria-expanded={scheduling} onClick={() => setScheduling(!scheduling)}>Перенести</button>
    </div>}
    {scheduling && <form onSubmit={schedule} className={styles.actions}>
      <label>Срок <input type="date" disabled={disabled} value={date} onChange={(event) => setDate(event.target.value)} /></label>
      <button disabled={disabled}>Сохранить срок</button>
    </form>}
  </li>;
}

export function Today({ workspaceId, canEdit, openOnly }: {
  workspaceId: string; canEdit: boolean; openOnly: boolean;
}) {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [after, setAfter] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [day] = useState(localDay);
  const [priority, setPriority] = useState<Priority | "">("");
  const [tagInput, setTagInput] = useState("");
  const [tag, setTag] = useState("");
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/tasks`;
  const params = new URLSearchParams({ day, include_completed: String(!openOnly) });
  if (priority) params.set("priority", priority);
  if (tag) params.set("tag", tag);
  const todayUrl = `${url}/today?${params}`;

  function applyUpdate(updated: Task) {
    const belongsToToday = (!updated.due_date && !updated.start_date) ||
      Boolean(updated.due_date && updated.due_date <= day) ||
      Boolean(updated.start_date && updated.start_date <= day);
    const visible = belongsToToday && (!openOnly || updated.status === "open") &&
      (!priority || updated.priority === priority) && (!tag || updated.tags.includes(tag));
    setTasks((list) => list.flatMap((item) => item.id === updated.id ? visible ? [updated] : [] : [item]));
  }

  useEffect(() => {
    const request = new AbortController();
    void json<TaskPage>(todayUrl, { signal: request.signal }).then((page) => {
      if (request.signal.aborted) return;
      setTasks(page.items);
      setAfter(page.next_cursor ?? null);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [todayUrl, refresh]);

  async function more() {
    if (!after || busy) return;
    setBusy(true);
    setError("");
    try {
      const page = await json<TaskPage>(`${todayUrl}&after=${encodeURIComponent(after)}`);
      setTasks((list) => [...list, ...page.items]);
      setAfter(page.next_cursor ?? null);
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function change(task: Task, values: TaskChange) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const updated = await write<Task>(`${url}/${task.id}`, values, "PATCH", { "If-Match": `"${task.version}"` });
      applyUpdate(updated);
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return <>
    <form className={styles.actions} onSubmit={(event) => {
      event.preventDefault();
      const filter = tagInput.trim().toLowerCase();
      if (filter === tag) return;
      setError("");
      setLoading(true);
      setTag(filter);
    }}>
      <label>Приоритет задач <select value={priority} disabled={busy || loading} onChange={(event) => {
        const value = event.target.value;
        if (value !== "" && value !== "low" && value !== "normal" && value !== "high") return;
        setError("");
        setLoading(true);
        setPriority(value);
      }}>
        <option value="">Любой</option>
        {Object.entries(priorities).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
      </select></label>
      <label>Фильтр по тегу <input value={tagInput} maxLength={32} onChange={(event) => setTagInput(event.target.value)} /></label>
      <button disabled={busy || loading}>Применить тег</button>
    </form>
    {loading && <p role="status">Загружаем задачи…</p>}
    {error && <>
      <p role="alert">{error}</p>
      <button type="button" disabled={busy || loading} onClick={() => {
        setError("");
        setLoading(true);
        setRefresh((value) => value + 1);
      }}>Обновить список</button>
    </>}
    {!loading && !error && tasks.length === 0 && <p>На сегодня пока нет задач.</p>}
    {groups.map((group) => {
      const items = tasks.filter((task) => groupTask(task, day) === group);
      return items.length > 0 && <section key={group}>
        <h2>{group}</h2>
        <ul className={styles.items}>{items.map((task) => <TaskRow key={`${task.id}:${task.version}`}
          task={task} disabled={busy || loading} change={canEdit ? (values) => change(task, values) : null}
          onSaved={applyUpdate} />)}</ul>
      </section>;
    })}
    {after && <button type="button" disabled={busy || loading} onClick={more}>Показать ещё</button>}
  </>;
}
