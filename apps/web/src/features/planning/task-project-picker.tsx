"use client";

import { useEffect, useRef, useState } from "react";
import type { components } from "@synapsex/api-client";
import { json, workspaceErrorMessage } from "../../shared/workspace-api";

type ProjectPage = components["schemas"]["ProjectPage"];
type TaskProject = components["schemas"]["TaskProject"];

export function TaskProjectPicker({ workspaceId, taskId, value, disabled, onChange }: {
  workspaceId: string; taskId: string; value: string | null | undefined;
  disabled: boolean; onChange: (value: string | null) => void;
}) {
  const workspace = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}`;
  const [current, setCurrent] = useState<TaskProject | null>();
  const [page, setPage] = useState<ProjectPage>();
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    request.current = controller;
    const options = { signal: controller.signal };
    void Promise.all([
      json<TaskProject | null>(`${workspace}/tasks/${encodeURIComponent(taskId)}/project`, options),
      json<ProjectPage>(`${workspace}/projects`, options),
    ]).then(([linked, projects]) => {
      if (controller.signal.aborted) return;
      setCurrent(linked);
      setPage(projects);
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false);
    });
    return () => request.current?.abort();
  }, [workspace, taskId, revision]);

  async function more(after: string) {
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setError("");
    try {
      const next = await json<ProjectPage>(`${workspace}/projects?after=${encodeURIComponent(after)}`, { signal: controller.signal });
      if (!controller.signal.aborted) {
        setPage((previous) => ({ ...next, items: [...(previous?.items ?? []), ...next.items] }));
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(workspaceErrorMessage(failure));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  const selected = value === undefined ? current?.id ?? "" : value ?? "";
  const items = page?.items.filter((item) => item.project_owner !== false) ?? [];
  return <>
    <label>Проект <select value={selected} disabled={disabled || busy || !page}
      onChange={(event) => onChange(event.target.value || null)}>
      <option value="">Без проекта</option>
      {selected && !items.some((item) => item.id === selected) &&
        <option value={selected}>{selected === current?.id ? current.name : "Выбранный проект"}</option>}
      {items.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
    </select></label>
    {busy && <p role="status">Загружаем проекты…</p>}
    {error && <p role="status">{error}</p>}
    {(page?.next_cursor || error) && <button type="button" disabled={disabled || busy} onClick={() => {
      if (page?.next_cursor) void more(page.next_cursor);
      else {
        setBusy(true);
        setError("");
        setRevision((value) => value + 1);
      }
    }}>{error ? "Повторить загрузку проектов" : "Загрузить ещё проекты"}</button>}
  </>;
}
