"use client";

import Link from "next/link";
import { useEffect, useRef, useState, useSyncExternalStore, type CSSProperties, type FormEvent } from "react";
import { BrandMark } from "../../brand-mark";
import { createInboxItem, type InboxKind } from "../../../features/inbox/api";
import { InboxList } from "../../../features/inbox/inbox-list";
import { TaskList } from "../../../features/planning/today";
import { Calendar } from "../../../features/planning/calendar";
import { FocusTimer } from "../../../features/planning/focus-timer";
import { Notifications } from "../../../features/planning/notifications";
import { Crm } from "../../../features/crm/orders";
import { Projects } from "../../../features/projects/projects";
import { Knowledge } from "../../../features/knowledge/knowledge";
import { Conversations } from "../../../features/ai/conversations";
import { workspaceErrorMessage } from "../../../shared/workspace-api";
import { PaneDivider } from "../../../shared/pane-divider";
import styles from "./workspace.module.css";

const labels = {
  today: "Сегодня",
  tasks: "Задачи",
  inbox: "Входящие",
  calendar: "Календарь",
  upcoming: "Предстоящие",
  projects: "Проекты",
  clients: "Заказчики",
  knowledge: "База знаний",
  ai: "AI-студия",
  automation: "Автоматизации",
  finance: "Финансы",
  analytics: "Аналитика",
  settings: "Настройки",
};
type Section = keyof typeof labels;
type Preferences = {
  dark: boolean;
  collapsed: boolean;
  openOnly: boolean;
  favorites: Section[];
  hidden: Section[];
  sidebarWidth: number;
  detailsWidth: number;
};
type WorkspaceState =
  | { kind: "loading" }
  | { kind: "ready"; name: string; canEdit: boolean }
  | { kind: "signed-out" | "denied" | "offline" | "error" };

const sections = Object.keys(labels) as Section[];
const customSections = sections.filter((section) => section !== "settings");
const mobileSections: Section[] = ["today", "projects", "ai"];
const defaults: Preferences = { dark: false, collapsed: false, openOnly: true, favorites: [], hidden: [], sidebarWidth: 216, detailsWidth: 330 };
const preferenceEvent = "synapsex:preferences";

function isSection(value: string): value is Section {
  return Object.hasOwn(labels, value);
}

function subscribeHash(update: () => void) {
  window.addEventListener("hashchange", update);
  return () => window.removeEventListener("hashchange", update);
}

function subscribePreferences(update: () => void) {
  window.addEventListener("storage", update);
  window.addEventListener(preferenceEvent, update);
  return () => {
    window.removeEventListener("storage", update);
    window.removeEventListener(preferenceEvent, update);
  };
}

function readPreferences(key: string) {
  try { return localStorage.getItem(key) ?? ""; } catch { return ""; }
}

function parsePreferences(value: string): Preferences {
  if (!value) return defaults;
  try {
    const saved: Partial<Preferences> = JSON.parse(value);
    return {
      dark: saved.dark === true,
      collapsed: saved.collapsed === true,
      openOnly: saved.openOnly !== false,
      favorites: customSections.filter((section) => saved.favorites?.includes(section)),
      hidden: customSections.filter((section) => saved.hidden?.includes(section)),
      sidebarWidth: typeof saved.sidebarWidth === "number" ? Math.min(336, Math.max(168, saved.sidebarWidth)) : defaults.sidebarWidth,
      detailsWidth: typeof saved.detailsWidth === "number" ? Math.min(500, Math.max(270, saved.detailsWidth)) : defaults.detailsWidth,
    };
  } catch {
    return defaults;
  }
}

export function WorkspaceShell({ id }: { id: string }) {
  const [workspace, setWorkspace] = useState<WorkspaceState>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState("");
  const [draftKind, setDraftKind] = useState<InboxKind>("text");
  const [inboxRevision, setInboxRevision] = useState(0);
  const [createError, setCreateError] = useState("");
  const [creating, setCreating] = useState(false);
  const submission = useRef<{ workspace: string; body: string; kind: InboxKind; key: string } | null>(null);
  const [temporaryPreferences, setTemporaryPreferences] = useState<Preferences | null>(null);
  const [panePreview, setPanePreview] = useState<Partial<Pick<Preferences, "sidebarWidth" | "detailsWidth">>>({});
  const commands = useRef<HTMLDialogElement>(null);
  const quickCreate = useRef<HTMLDialogElement>(null);
  const more = useRef<HTMLDialogElement>(null);
  const search = useRef<HTMLButtonElement>(null);
  const preferenceKey = `synapsex:workspace-ui:${id}`;
  const stored = useSyncExternalStore(subscribePreferences, () => readPreferences(preferenceKey), () => "");
  const preferences = temporaryPreferences ?? parsePreferences(stored);
  const sidebarWidth = panePreview.sidebarWidth ?? preferences.sidebarWidth;
  const detailsWidth = panePreview.detailsWidth ?? preferences.detailsWidth;
  const hash = useSyncExternalStore(subscribeHash, () => window.location.hash.slice(1), () => "");
  const record = /^(projects|clients)\/([\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12})$/i.exec(hash);
  const conversation = /^ai\/(order|project)\/([\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12})$/.exec(hash);
  const section = conversation ? "ai" : record?.[1] ?? hash;
  const current = isSection(section) ? section : "today";

  useEffect(() => {
    const request = new AbortController();
    void fetch(`/api/v1/workspaces/${encodeURIComponent(id)}`, {
      cache: "no-store",
      signal: request.signal,
      redirect: "error",
    }).then(async (response) => {
      if (response.status === 401) return setWorkspace({ kind: "signed-out" });
      if (response.status === 404) return setWorkspace({ kind: "denied" });
      if (!response.ok) return setWorkspace({ kind: "error" });
      const { name, role }: import("@synapsex/api-client").components["schemas"]["Workspace"] =
        await response.json();
      const canEdit = role === "owner" || role === "admin" || role === "member";
      if (!request.signal.aborted) setWorkspace({ kind: "ready", name, canEdit });
    }).catch(() => {
      if (!request.signal.aborted) setWorkspace({ kind: navigator.onLine ? "error" : "offline" });
    });
    return () => request.abort();
  }, [id, attempt]);

  useEffect(() => {
    function openCommands(event: KeyboardEvent) {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "k") return;
      if (document.querySelector("dialog[open]") || !commands.current) return;
      event.preventDefault();
      setQuery("");
      commands.current.showModal();
    }
    window.addEventListener("keydown", openCommands);
    return () => window.removeEventListener("keydown", openCommands);
  }, []);

  function updatePreferences(changes: Partial<Preferences>) {
    const next = { ...preferences, ...changes };
    try {
      // Only presentation preferences are persisted in the browser.
      localStorage.setItem(preferenceKey, JSON.stringify(next));
      window.dispatchEvent(new Event(preferenceEvent));
    } catch {
      setTemporaryPreferences(next);
    }
  }

  function togglePreference(key: "favorites" | "hidden", section: Section) {
    const items = preferences[key];
    updatePreferences({ [key]: items.includes(section) ? items.filter((item) => item !== section) : [...items, section] });
  }

  function resizePane(key: "sidebarWidth" | "detailsWidth", width: number, commit: boolean) {
    setPanePreview(commit ? {} : { [key]: width });
    if (commit) updatePreferences({ [key]: width });
  }

  async function saveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = draft.trim();
    if (!body || creating) return;
    // A retry after an interrupted response must keep the original creation key.
    const old = submission.current;
    const attempt = old?.workspace === id && old.body === body && old.kind === draftKind
      ? old
      : { workspace: id, body, kind: draftKind, key: crypto.randomUUID() };
    submission.current = attempt;
    setCreating(true);
    setCreateError("");
    try {
      await createInboxItem(id, body, attempt.key, attempt.kind);
      submission.current = null;
      setDraft("");
      setInboxRevision((revision) => revision + 1);
      quickCreate.current?.close();
      window.location.hash = "inbox";
    } catch (error) {
      setCreateError(workspaceErrorMessage(error));
    } finally {
      setCreating(false);
    }
  }

  if (workspace.kind !== "ready") {
    const messages = {
      loading: "Проверяем доступ…",
      "signed-out": "Войдите, чтобы открыть рабочее пространство.",
      denied: "Рабочее пространство недоступно.",
      offline: "Нет подключения к сети.",
      error: "Не удалось открыть рабочее пространство.",
    };
    return (
      <main>
        <p role="status">{messages[workspace.kind]}</p>
        {workspace.kind !== "loading" && <Link href="/login">К выбору пространства</Link>}
        {(workspace.kind === "offline" || workspace.kind === "error") && (
          <button type="button" onClick={() => { setWorkspace({ kind: "loading" }); setAttempt(attempt + 1); }}>
            Повторить
          </button>
        )}
      </main>
    );
  }

  const visible = sections.filter((section) => !preferences.hidden.includes(section));
  const favorites = visible.filter((section) => preferences.favorites.includes(section));
  const regular = visible.filter((section) => !preferences.favorites.includes(section));
  const matches = visible.filter((section) =>
    labels[section].toLocaleLowerCase("ru").includes(query.trim().toLocaleLowerCase("ru")),
  );

  function renderLinks(items: Section[]) {
    return items.map((section) => (
      <a key={section} href={`#${section}`} aria-current={section === current ? "page" : undefined} onClick={(event) => event.currentTarget.closest("dialog")?.close()}>
        {labels[section]}
      </a>
    ));
  }

  return (
    <div className={styles.shell} data-theme={preferences.dark ? "dark" : "light"} data-collapsed={preferences.collapsed}
      style={{ "--sidebar-width": `${sidebarWidth}px` } as CSSProperties}>
      <a className={styles.skip} href="#workspace-content" onClick={(event) => {
        event.preventDefault();
        document.getElementById("workspace-content")?.focus();
      }}>К содержимому</a>
      <aside className={styles.sidebar} id="workspace-navigation">
        <Link href="/" className={styles.brand}><BrandMark size={36} /> SynapseX</Link>
        <nav className={styles.navigation} aria-label="Разделы">
          {favorites.length > 0 && <div className={styles.group} role="group" aria-label="Избранное">{renderLinks(favorites)}</div>}
          {renderLinks(regular)}
        </nav>
      </aside>
      <div className={styles.sidebarEdge}>
        {!preferences.collapsed && <PaneDivider className={styles.divider} label="Ширина навигации"
          width={sidebarWidth} minimum={168} maximum={336}
          onResize={(width, commit) => resizePane("sidebarWidth", width, commit)} />}
        <button type="button" className={styles.edgeToggle} aria-controls="workspace-navigation"
          aria-expanded={!preferences.collapsed} aria-label={preferences.collapsed ? "Показать навигацию" : "Свернуть навигацию"}
          onClick={() => updatePreferences({ collapsed: !preferences.collapsed })}>
          <span aria-hidden="true">{preferences.collapsed ? "›" : "‹"}</span>
        </button>
      </div>
      <main className={styles.main}>
        <header className={styles.header}>
          <div className={styles.actions}>
            <Link href="/login">{workspace.name}</Link>
          </div>
          <div className={styles.actions}>
            <button type="button" className={styles.toolbarButton} ref={search} onClick={() => { setQuery(""); commands.current?.showModal(); }}>
              <span aria-hidden="true">⌕</span> Поиск <kbd>Ctrl K</kbd>
            </button>
            <Notifications key={id} workspaceId={id} />
            {workspace.canEdit && <FocusTimer key={`focus:${id}`} workspaceId={id} />}
            {workspace.canEdit && <button type="button" className={styles.toolbarButton} onClick={() => quickCreate.current?.showModal()}>+ Добавить</button>}
          </div>
        </header>
        <section className={styles.content} id="workspace-content" data-section={current} tabIndex={-1}>
          {current === "today" && <time className={styles.muted} suppressHydrationWarning>{new Intl.DateTimeFormat("ru", { dateStyle: "full" }).format(new Date())}</time>}
          <h1>{labels[current]}</h1>
          {current === "settings" ? (
            <>
              <button type="button" aria-pressed={preferences.dark} onClick={() => updatePreferences({ dark: !preferences.dark })}>Тёмная тема</button>
              <fieldset>
                <legend>Разделы</legend>
                {customSections.map((section) => (
                  <div className={styles.row} key={section}>
                    <span>{labels[section]}</span>
                    <label><input type="checkbox" checked={!preferences.hidden.includes(section)} onChange={() => togglePreference("hidden", section)} /> Показывать {labels[section]}</label>
                    <label><input type="checkbox" checked={preferences.favorites.includes(section)} onChange={() => togglePreference("favorites", section)} /> В избранном {labels[section]}</label>
                  </div>
                ))}
              </fieldset>
            </>
          ) : current === "today" ? (
            <div className={styles.sheet}>
              <div className={styles.row}>
                <h2>План на день</h2>
                <button type="button" aria-pressed={preferences.openOnly} onClick={() => updatePreferences({ openOnly: !preferences.openOnly })}>Только открытые</button>
              </div>
              <TaskList key={String(preferences.openOnly)} view="today" workspaceId={id} canEdit={workspace.canEdit} openOnly={preferences.openOnly}
                detailsWidth={detailsWidth} onResize={(width, commit) => resizePane("detailsWidth", width, commit)} />
            </div>
          ) : current === "tasks" ? (
            <TaskList key="all-tasks" view="all" workspaceId={id} canEdit={workspace.canEdit}
              detailsWidth={detailsWidth} onResize={(width, commit) => resizePane("detailsWidth", width, commit)} />
          ) : current === "upcoming" ? (
            <TaskList key="upcoming" view="upcoming" workspaceId={id} canEdit={workspace.canEdit}
              detailsWidth={detailsWidth} onResize={(width, commit) => resizePane("detailsWidth", width, commit)} />
          ) : current === "calendar" ? (
            <Calendar workspaceId={id} canEdit={workspace.canEdit}
              detailsWidth={detailsWidth} onResize={(width, commit) => resizePane("detailsWidth", width, commit)} />
          ) : current === "inbox" ? (
            <InboxList key={inboxRevision} workspaceId={id} canEdit={workspace.canEdit} />
          ) : current === "clients" ? (
            <Crm key={record?.[2] ?? id} workspaceId={id} canEdit={workspace.canEdit} orderId={record?.[2]} />
          ) : current === "projects" ? (
            <Projects workspaceId={id} projectId={record?.[2]} canEdit={workspace.canEdit} />
          ) : current === "knowledge" ? (
            <Knowledge key={id} workspaceId={id} canEdit={workspace.canEdit} />
          ) : current === "ai" ? (
            <Conversations key={hash} workspaceId={id} canEdit={workspace.canEdit}
              context={conversation ? {
                kind: conversation[1] === "order" ? "order" : "project", id: conversation[2],
              } : undefined} />
          ) : (
            <p className={styles.muted}>Раздел пока недоступен.</p>
          )}
        </section>
      </main>
      <nav className={`${styles.navigation} ${styles.mobile}`} aria-label="Разделы на телефоне">
        {renderLinks(mobileSections.filter((section) => visible.includes(section)))}
        <button type="button" onClick={() => more.current?.showModal()}>Ещё</button>
      </nav>
      <dialog ref={more} aria-labelledby="workspace-more">
        <h2 id="workspace-more">Разделы</h2>
        <nav className={styles.navigation}>{renderLinks(visible)}</nav>
        <form method="dialog"><button>Закрыть</button></form>
      </dialog>
      <dialog ref={commands} aria-labelledby="workspace-commands" onClose={() => search.current?.focus()}>
        <h2 id="workspace-commands">Перейти к разделу</h2>
        <label>Название раздела <input type="search" autoFocus value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        <nav className={styles.navigation} aria-label="Результаты поиска">
          {renderLinks(matches)}
          {matches.length === 0 && <p role="status">Раздел не найден.</p>}
        </nav>
        <form method="dialog"><button>Закрыть</button></form>
      </dialog>
      <dialog ref={quickCreate} aria-labelledby="workspace-quick-create" onCancel={(event) => {
        if (creating) event.preventDefault();
      }}>
        <h2 id="workspace-quick-create">Добавить во входящие</h2>
        <form onSubmit={saveDraft}>
          <label>Тип записи <select value={draftKind} disabled={creating} onChange={(event) => {
            setDraftKind(event.target.value === "link" ? "link" : "text");
            setCreateError("");
          }}>
            <option value="text">Текст</option>
            <option value="link">Ссылка</option>
          </select></label>
          {draftKind === "link"
            ? <label>Ссылка <input type="url" required value={draft} maxLength={500} disabled={creating} onChange={(event) => setDraft(event.target.value)} /></label>
            : <label>Текст <textarea required autoFocus value={draft} maxLength={500} disabled={creating} onChange={(event) => setDraft(event.target.value)} /></label>}
          {createError && <p role="alert">{createError}</p>}
          <div className={styles.actions}>
            <button className={styles.primary} disabled={creating || !draft.trim()}>{creating ? "Сохраняем…" : "Сохранить"}</button>
            <button type="button" disabled={creating} onClick={() => quickCreate.current?.close()}>Отмена</button>
          </div>
        </form>
      </dialog>
    </div>
  );
}
