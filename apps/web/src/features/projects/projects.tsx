"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import { localDay } from "../../shared/local-day";
import common from "../../shared/record-list.module.css";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";
import { ProjectMilestones } from "./project-milestones";
import { PortfolioEditor } from "./portfolio-editor";
import { Attachments } from "../files/attachments";
import { ProjectAccess } from "./project-access";
import styles from "./projects.module.css";

type Project = components["schemas"]["Project"];
type Page = components["schemas"]["ProjectPage"];
type UpcomingTask = components["schemas"]["ProjectUpcomingTask"];

const taskDate = new Intl.DateTimeFormat("ru", { dateStyle: "long", timeZone: "UTC" });

export function Projects({ workspaceId, projectId, canEdit }: {
  workspaceId: string; projectId?: string; canEdit: boolean;
}) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/projects`;
  const [archived, setArchived] = useState(false);
  return projectId ? <ProjectOverview key={projectId} url={`${url}/${projectId}`} canEdit={canEdit} />
    : <ProjectList key={String(archived)} url={url} canEdit={canEdit} archived={archived}
      onToggle={() => setArchived((value) => !value)} />;
}

function ProjectOverview({ url, canEdit }: { url: string; canEdit: boolean }) {
  const [project, setProject] = useState<Project>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [archiveBusy, setArchiveBusy] = useState(false);
  const [archiveError, setArchiveError] = useState("");
  const [conflict, setConflict] = useState(false);

  const [draft, setDraft] = useState<components["schemas"]["PortfolioDraft"]>();

  async function changeProject(current: Project, action: "archive" | "completion") {
    setArchiveBusy(true);
    setArchiveError("");
    try {
      const payload = action === "archive" ? { archived: !current.archived_at } : { completed: !current.completed_at };
      setProject(await write<Project>(`${url}/${action}`, payload,
        "PATCH", { "If-Match": `"${current.version}"` }));
    } catch (failure) {
      setArchiveError(workspaceErrorMessage(failure));
      setConflict(failure instanceof WorkspaceApiError && failure.status === 409);
    } finally {
      setArchiveBusy(false);
    }
  }

  async function openDraft() {
    setArchiveBusy(true);
    setArchiveError("");
    try {
      setDraft(await write<components["schemas"]["PortfolioDraft"]>(`${url}/portfolio-draft`, undefined, "POST"));
    } catch (failure) { setArchiveError(workspaceErrorMessage(failure)); }
    finally { setArchiveBusy(false); }
  }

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
      <div className={styles.toolbar}>
        <h2>{project.name}</h2>
        <a href={`#ai/project/${project.id}`}>Диалоги проекта</a>
        {canEdit && project.project_owner !== false && <IconAction icon={project.archived_at ? "restore" : "archive"}
          label={project.archived_at ? "Восстановить проект" : "Архивировать проект"}
          disabled={archiveBusy || conflict} onClick={() => void changeProject(project, "archive")} />}
      </div>
      {project.archived_at && <p role="status">Проект в архиве.</p>}
      {project.completed_at && <p role="status">Проект завершён.</p>}
      {canEdit && project.project_owner !== false && <div className={common.actions}>
        <IconAction icon={project.completed_at ? "reopen" : "complete"}
          label={project.completed_at ? "Вернуть проект в работу" : "Завершить проект"}
          disabled={archiveBusy || conflict} onClick={() => void changeProject(project, "completion")} />
        {project.completed_at && <button type="button" disabled={archiveBusy || conflict}
          onClick={() => draft ? setDraft(undefined) : void openDraft()}>
          {draft ? "Закрыть черновик" : "Открыть черновик кейса"}
        </button>}
      </div>}
      {draft && <PortfolioEditor url={url} initial={draft} completed={Boolean(project.completed_at)} />}
      {archiveError && <p role="alert">{archiveError}</p>}
      {conflict && <button type="button" onClick={() => {
        setProject(undefined);
        setArchiveError("");
        setConflict(false);
        setRevision((value) => value + 1);
      }}>Обновить проект</button>}
      {project.order_id && <a href={`#clients/${project.order_id}`}>Открыть исходный заказ</a>}
      {project.description && <p>{project.description}</p>}
      <ProjectUpcoming url={url} />
      <ProjectMilestones url={`${url}/milestones`} canEdit={canEdit && project.project_owner !== false} />
      <Attachments root={url.slice(0, url.lastIndexOf("/projects/"))} kind="project" id={project.id}
        canEdit={canEdit && project.project_owner !== false} />
      {canEdit && project.project_owner !== false && <ProjectAccess url={`${url}/access`} />}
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

function ProjectList({ url, canEdit, archived, onToggle }: {
  url: string; canEdit: boolean; archived: boolean; onToggle: () => void;
}) {
  const [page, setPage] = useState<Page>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const [creating, setCreating] = useState(false);
  const [revision, setRevision] = useState(0);
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    request.current = controller;
    void json<Page>(archived ? `${url}?archived=true` : url, { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false);
    });
    return () => request.current?.abort();
  }, [url, revision, archived]);

  async function more(after: string) {
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    try {
      const params = new URLSearchParams({ after, archived: String(archived) });
      const next = await json<Page>(`${url}?${params}`, { signal: controller.signal });
      if (!controller.signal.aborted) setPage((prior) => ({ ...next, items: [...(prior?.items ?? []), ...next.items] }));
    } catch (failure) {
      if (!controller.signal.aborted) setError(workspaceErrorMessage(failure));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <section aria-label="Список проектов">
    <div className={styles.toolbar}>
      <button type="button" aria-pressed={archived} onClick={onToggle}>Архив проектов</button>
      {canEdit && !archived && <IconAction icon="add" label="Новый проект" aria-haspopup="dialog" onClick={() => setCreating(true)} />}
    </div>
    {busy && <p role="status">Загружаем проекты…</p>}
    {error && <div><p role="alert">{error}</p><button type="button" onClick={() => {
      setPage(undefined);
      setError("");
      setBusy(true);
      setRevision((value) => value + 1);
    }}>Обновить список</button></div>}
    {!busy && !error && page?.items.length === 0 && <p>{archived ? "Архив пуст." : "Проектов пока нет."}</p>}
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
