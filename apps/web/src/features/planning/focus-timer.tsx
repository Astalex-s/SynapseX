"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import styles from "../../shared/record-list.module.css";
import { json, workspaceErrorMessage, write } from "../../shared/workspace-api";
import { FocusHistory } from "./focus-history";

type Session = components["schemas"]["FocusSession"];
type Start = components["schemas"]["FocusStart"];
type Action = components["schemas"]["FocusCommand"]["action"];
type Options = components["schemas"]["TaskOptions"];

function clockText(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  return `${String(minutes).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}

export function FocusTimer({ workspaceId }: { workspaceId: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const pendingRequest = useRef<AbortController | null>(null);
  const openingAttempt = useRef<{ key: string; fingerprint: string } | null>(null);
  const [sample, setSample] = useState<{ session: Session | null; receivedAt: number }>();
  const [tick, setTick] = useState(0);
  const [kind, setKind] = useState<Start["kind"]>("focus");
  const [minutes, setMinutes] = useState({ focus: "25", break: "5" });
  const [task, setTask] = useState("");
  const [options, setOptions] = useState<Options>({ items: [], next_cursor: null });
  const [optionsError, setOptionsError] = useState("");
  const [optionsBusy, setOptionsBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [opened, setOpened] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [error, setError] = useState("");
  const root = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}`;
  const url = `${root}/focus`;
  const session = sample?.session ?? null;
  const used = session ? Math.min(session.planned_seconds * 1000, session.elapsed_ms +
    (session.status === "running" ? Math.max(0, tick - (sample?.receivedAt ?? tick)) : 0)) : 0;
  const remaining = session ? Math.ceil((session.planned_seconds * 1000 - used) / 1000) : 0;
  const active = Boolean(session && session.status !== "finished" && remaining > 0);

  useEffect(() => {
    if (!opened || !active) return;
    // Measure against the last server snapshot instead of counting browser interval callbacks.
    const timer = window.setInterval(() => setTick(performance.now()), 250);
    return () => window.clearInterval(timer);
  }, [opened, active]);

  useEffect(() => () => pendingRequest.current?.abort(), []);

  function show(current: Session | null) {
    const receivedAt = performance.now();
    setSample({ session: current, receivedAt });
    setTick(receivedAt);
  }

  async function load() {
    const request = new AbortController();
    pendingRequest.current?.abort();
    pendingRequest.current = request;
    setBusy(true);
    setError("");
    try {
      const current = await json<Session | null>(url, { signal: request.signal });
      if (!request.signal.aborted) show(current);
    } catch (failure) {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    } finally {
      if (!request.signal.aborted) setBusy(false);
    }
  }

  async function loadOptions(after?: string) {
    if (optionsBusy) return;
    setOptionsBusy(true);
    setOptionsError("");
    const query = new URLSearchParams({ open_only: "true" });
    if (after) query.set("after", after);
    try {
      const next = await json<Options>(`${root}/tasks/options?${query}`);
      setOptions((prior) => ({
        ...next, items: after ? [...prior.items, ...next.items] : next.items,
      }));
    } catch (failure) {
      setOptionsError(workspaceErrorMessage(failure));
    } finally {
      setOptionsBusy(false);
    }
  }

  async function run(operation: () => Promise<Session>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      show(await operation());
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const payload: Start = { kind, minutes: Number(minutes[kind]), task_id: kind === "focus" && task ? task : null };
    const fingerprint = JSON.stringify(payload);
    if (openingAttempt.current?.fingerprint !== fingerprint) {
      openingAttempt.current = { key: crypto.randomUUID(), fingerprint };
    }
    const key = openingAttempt.current.key;
    await run(async () => {
      const created = await write<Session>(url, payload, "POST", { "Idempotency-Key": key });
      openingAttempt.current = null;
      return created;
    });
  }

  function change(action: Action) {
    if (!session) return;
    void run(() => write<Session>(`${url}/${session.id}`, { action }, "PATCH", { "If-Match": `"${session.version}"` }));
  }

  return <>
    <IconAction icon="timer" label="Фокус" aria-haspopup="dialog" onClick={(event) => {
      trigger.current = event.currentTarget;
      dialog.current?.showModal();
      setOpened(true);
      void load();
      void loadOptions();
    }} />
    <dialog ref={dialog} aria-labelledby="workspace-focus" onClose={() => {
      setOpened(false);
      setHistoryOpen(false);
      trigger.current?.focus();
    }}>
      <h2 id="workspace-focus">Фокус и Pomodoro</h2>
      {busy && !sample && <p role="status">Загружаем таймер…</p>}
      {error && <p role="alert">{error}</p>}
      {session && <>
        <p>{session.kind === "focus" ? "Фокус" : "Перерыв"}{session.task_title && ` · ${session.task_title}`}</p>
        <p role="timer" aria-label="Оставшееся время"><strong>{clockText(remaining)}</strong></p>
        <p role="status">{active ? session.status === "paused" ? "На паузе" : "Идёт отсчёт" :
          `Сессия завершена. Фактическое время ${clockText(session.corrected_seconds ?? Math.floor(used / 1000))}.`}</p>
      </>}
      {active && <div className={styles.actions}>
        {session?.status === "paused"
          ? <button type="button" disabled={busy} onClick={() => change("resume")}>Продолжить</button>
          : <button type="button" disabled={busy} onClick={() => change("pause")}>Пауза</button>}
        <button type="button" disabled={busy} onClick={() => change("finish")}>Завершить сессию</button>
      </div>}
      {!active && sample && <form className={styles.editor} onSubmit={start}>
        <label>Интервал <select value={kind} disabled={busy} onChange={(event) =>
          setKind(event.target.value === "break" ? "break" : "focus")}>
          <option value="focus">Фокус</option><option value="break">Перерыв</option>
        </select></label>
        <label>Длительность, мин <input type="number" min={1} max={180} step={1} required disabled={busy}
          value={minutes[kind]} onChange={(event) => setMinutes({ ...minutes, [kind]: event.target.value })} /></label>
        {kind === "focus" && <label>Задача <select value={task} disabled={busy || optionsBusy}
          onChange={(event) => setTask(event.target.value)}>
          <option value="">Без задачи</option>
          {task && !options.items.some((item) => item.id === task) && <option value={task}>Выбранная задача</option>}
          {options.items.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>}
        {kind === "focus" && (optionsError || options.next_cursor) && <button type="button" disabled={busy || optionsBusy}
          onClick={() => void loadOptions(options.next_cursor ?? undefined)}>
          {optionsError ? "Повторить загрузку задач" : "Загрузить ещё задачи"}
        </button>}
        {kind === "focus" && optionsError && <p role="status">{optionsError}</p>}
        <button disabled={busy}>Запустить</button>
      </form>}
      <div className={styles.actions}>
        <button type="button" disabled={busy} onClick={() => void load()}>Обновить состояние</button>
        <button type="button" aria-expanded={historyOpen} onClick={() => setHistoryOpen(!historyOpen)}>История сессий</button>
        <button type="button" onClick={() => dialog.current?.close()}>Закрыть</button>
      </div>
      {historyOpen && <FocusHistory url={url} onChanged={(updated) => {
        if (updated.id === session?.id) show(updated);
      }} />}
    </dialog>
  </>;
}
