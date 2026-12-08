"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import { localDay } from "../../shared/local-day";
import common from "../../shared/record-list.module.css";
import { json, workspaceErrorMessage, write } from "../../shared/workspace-api";
import { ProjectMilestones } from "./project-milestones";
import styles from "./projects.module.css";

type Project = components["schemas"]["Project"];
type Page = components["schemas"]["ProjectPage"];
type UpcomingTask = components["schemas"]["ProjectUpcomingTask"];

const taskDate = new Intl.DateTimeFormat("ru", { dateStyle: "long", timeZone: "UTC" });

export function Projects({ workspaceId, projectId, canEdit }: {
  workspaceId: string; projectId?: string; canEdit: boolean;
}) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/projects`;
  return projectId ? <ProjectOverview key={projectId} url={`${url}/${projectId}`} canEdit={canEdit} />
    : <ProjectList url={url} canEdit={canEdit} />;
}

function ProjectOverview({ url, canEdit }: { url: string; canEdit: boolean }) {
  const [project, setProject] = useState<Project>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const request = new AbortController();
    void json<Project>(url, { signal: request.signal }).then((result) => {
      if (!request.signal.aborted) setProject(result);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    });
    return () => request.abort();
  }, [url, revision]);

  return <section className={styles.overview} aria-label="Обзор проекта">
    <a href="#projects">Все проекты</a>
    {!project && !error && <p role="status">Загружаем проект…</p>}
    {error && <><p role="alert">{error}</p><button type="button" onClick={() => {
      setError("");
      setRevision((value) => value + 1);
    }}>Повторить</button></>}
    {project && <>
      <h2>{project.name}</h2>
      {project.order_id && <a href={`#clients/${project.order_id}`}>Открыть исходный заказ</a>}
      {project.description && <p>{project.description}</p>}
      <ProjectUpcoming url={url} />
      <ProjectMilestones url={`${url}/milestones`} canEdit={canEdit} />
    </>}
  </section>;
}

function ProjectUpcoming({ url }: { url: string }) {
  const [items, setItems] = useState<UpcomingTask[]>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    // Send the browser's calendar date, since UTC can fall on a different day near midnight.
    void json<UpcomingTask[]>(`${url}/upcoming-tasks?day=${localDay()}`, { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setItems(result);
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(workspaceErrorMessage(failure));
    });
    return () => controller.abort();
  }, [url, revision]);

  return <section aria-labelledby="project-upcoming-title">
    <h3 id="project-upcoming-title">Ближайшие задачи</h3>
    {!items && !error && <p role="status">Загружаем задачи…</p>}
    {error && <><p role="alert">{error}</p><button type="button" onClick={() => {
      setError("");
      setRevision((value) => value + 1);
    }}>Повторить загрузку задач</button></>}
    {items?.length === 0 && <p>Нет открытых задач с датой на сегодня или позже.</p>}
    {Boolean(items?.length) && <ul className={`${common.items} ${styles.rows}`}>
      {items?.map((task) => <li key={task.id}>
        {task.title}
        <time dateTime={task.day}>{taskDate.format(new Date(task.day))}</time>
      </li>)}
    </ul>}
  </section>;
}

function ProjectList({ url, canEdit }: { url: string; canEdit: boolean }) {
  const [page, setPage] = useState<Page>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const [creating, setCreating] = useState(false);
  const [revision, setRevision] = useState(0);
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    request.current = controller;
    void json<Page>(url, { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false);
    });
    return () => request.current?.abort();
  }, [url, revision]);

  async function more(after: string) {
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    try {
      const next = await json<Page>(`${url}?after=${encodeURIComponent(after)}`, { signal: controller.signal });
      if (!controller.signal.aborted) setPage((prior) => ({ ...next, items: [...(prior?.items ?? []), ...next.items] }));
    } catch (failure) {
      if (!controller.signal.aborted) setError(workspaceErrorMessage(failure));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <section aria-label="Список проектов">
    {canEdit && <div className={styles.toolbar}>
      <IconAction icon="add" label="Новый проект" aria-haspopup="dialog" onClick={() => setCreating(true)} />
    </div>}
    {busy && <p role="status">Загружаем проекты…</p>}
    {error && <div><p role="alert">{error}</p><button type="button" onClick={() => {
      setPage(undefined);
      setError("");
      setBusy(true);
      setRevision((value) => value + 1);
    }}>Обновить список</button></div>}
    {!busy && !error && page?.items.length === 0 && <p>Проектов пока нет.</p>}
    {Boolean(page?.items.length) && <ul className={`${common.items} ${styles.rows}`}>
      {page?.items.map((item) => <li key={item.id}>
        <a href={`#projects/${item.id}`}>{item.name}</a>
        <span>{item.order_id ? "Из заказа" : "Личный"}</span>
      </li>)}
    </ul>}
    {page?.next_cursor && !error && <button type="button" disabled={busy}
      onClick={() => page.next_cursor && void more(page.next_cursor)}>Ещё проекты</button>}
    {creating && <CreateProject url={url} onClose={() => setCreating(false)} />}
  </section>;
}

function CreateProject({ url, onClose }: { url: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const attempt = useRef<{ payload: string; key: string } | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const payload = { name: name.trim(), description };
    if (!payload.name) {
      setError("Введите название проекта.");
      return;
    }
    // A retry after a lost response must reuse the same key for the same draft.
    const fingerprint = JSON.stringify(payload);
    if (attempt.current?.payload !== fingerprint) attempt.current = { payload: fingerprint, key: crypto.randomUUID() };
    setBusy(true);
    setError("");
    try {
      const project = await write<Project>(url, payload, "POST", { "Idempotency-Key": attempt.current.key });
      window.location.hash = `projects/${project.id}`;
      onClose();
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return <dialog ref={dialog} aria-labelledby="create-project-title" onCancel={(event) => {
    event.preventDefault();
    if (!busy) onClose();
  }}>
    <div className={styles.toolbar}>
      <h2 id="create-project-title">Новый проект</h2>
      <IconAction icon="close" label="Закрыть создание проекта" disabled={busy} onClick={onClose} />
    </div>
    {error && <p role="alert">{error}</p>}
    <form className={`${common.editor} ${styles.form}`} onSubmit={submit}>
      <label>Название <input required maxLength={200} value={name} readOnly={busy}
        onChange={(event) => setName(event.target.value)} /></label>
      <label>Описание <textarea rows={5} maxLength={50000} value={description} readOnly={busy}
        onChange={(event) => setDescription(event.target.value)} /></label>
      <button disabled={busy}>{busy ? "Создаём…" : "Создать проект"}</button>
    </form>
  </dialog>;
}
