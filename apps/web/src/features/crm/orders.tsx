"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@synapsex/api-client";
import { IconAction } from "../../shared/icon-action";
import { Attachments } from "../files/attachments";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";
import common from "../../shared/record-list.module.css";
import { eventInstant, localDateTime } from "../planning/event-time";
import { Clients } from "./clients";
import { OrderExcel } from "./order-excel";
import styles from "./orders.module.css";

type Order = components["schemas"]["Order"];
type Input = components["schemas"]["OrderInput"];
type Page = components["schemas"]["OrderPage"];
type Summary = Page["items"][number];
type History = components["schemas"]["OrderHistory"];
type Status = NonNullable<Input["status"]>;

const statuses = {
  new: "Новый", responded: "Отклик отправлен", waiting: "Ожидает ответа",
  in_progress: "В работе", awaiting_payment: "Ожидает оплаты", completed: "Завершён",
  rejected: "Отказ", archived: "Архив",
} satisfies Record<Status, string>;
const platforms = ["FL.ru", "Freelance.ru", "Kwork", "Zerocoder", "Telegram", "Habr Freelance", "Upwork", "Weblancer"];
const formatDate = new Intl.DateTimeFormat("ru", { dateStyle: "short", timeStyle: "short" });
const empty: Input = { title: "", platform: "", description: "", response_text: "", comment: "",
  currency: "RUB", status: "new" };
const amountFields = { quoted_amount: "Стоимость", commission: "Комиссия", tax: "Налог" } as const;
const textFields = { description: "Текст заказа", response_text: "Отклик", comment: "Комментарий" } as const;

function StatusOptions() {
  return Object.entries(statuses).map(([value, name]) => <option key={value} value={value}>{name}</option>);
}

function fieldsOf(order: Order): Input {
  const { title, platform, description, source_url, response_text, comment, source_at,
    quoted_amount, commission, tax, currency, status } = order;
  return { title, platform, description, source_url, response_text, comment, source_at,
    quoted_amount, commission, tax, currency, status };
}

function OrderDate({ item }: { item: Summary }) {
  const date = item.source_at ?? item.created_at;
  return <time dateTime={date}>{formatDate.format(new Date(date))}</time>;
}

export function Crm({ workspaceId, canEdit, orderId }: { workspaceId: string; canEdit: boolean; orderId?: string }) {
  const sections = { orders: "Заказы", client: "Клиенты", lead: "Лиды" } as const;
  const [section, setSection] = useState<keyof typeof sections>("orders");
  return <div className={styles.registry}>
    <div className={common.actions} role="group" aria-label="Разделы заказчиков">
      {(["orders", "client", "lead"] as const).map((value) => <button key={value} type="button"
        aria-pressed={section === value} onClick={() => setSection(value)}>{sections[value]}</button>)}
    </div>
    {section === "orders" ? <Orders workspaceId={workspaceId} canEdit={canEdit} orderId={orderId} /> :
      <Clients key={section} workspaceId={workspaceId} kind={section} canEdit={canEdit} />}
  </div>;
}

function Orders({ workspaceId, canEdit, orderId }: { workspaceId: string; canEdit: boolean; orderId?: string }) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/orders`;
  const [query, setQuery] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [page, setPage] = useState<Page>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [compact, setCompact] = useState(false);
  const [selected, setSelected] = useState<string | null | undefined>(orderId);
  const requester = useRef<AbortController | null>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const region = useRef<HTMLDivElement>(null);

  function reload() {
    requester.current?.abort();
    setPage(undefined);
    setLoading(true);
    setError("");
    setRefresh((value) => value + 1);
  }

  useEffect(() => {
    const request = new AbortController();
    requester.current = request;
    void json<Page>(`${url}?${query}`, { signal: request.signal }).then((result) => {
      if (!request.signal.aborted) setPage(result);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => requester.current?.abort();
  }, [url, query, refresh]);

  async function more(after: string) {
    const request = new AbortController();
    requester.current = request;
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams(query);
      params.set("after", after);
      const next = await json<Page>(`${url}?${params}`, { signal: request.signal });
      if (!request.signal.aborted) setPage((prior) => ({ ...next, items: [...(prior?.items ?? []), ...next.items] }));
    } catch (failure) {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    } finally { if (!request.signal.aborted) setLoading(false); }
  }

  function close() {
    if (selected === orderId && orderId) window.location.hash = "clients";
    setSelected(undefined);
    requestAnimationFrame(() => (trigger.current?.isConnected ? trigger.current : region.current)?.focus());
  }

  function orderButton(item: Summary) {
    return <button type="button" aria-haspopup="dialog" onClick={(event) => {
      trigger.current = event.currentTarget;
      setSelected(item.id);
    }}>{item.title}</button>;
  }

  return <div ref={region} className={styles.registry} tabIndex={-1}>
    <div className={styles.toolbar}>
      <form className={styles.filters} onSubmit={(event) => {
        event.preventDefault();
        const next = new URLSearchParams();
        for (const [key, value] of new FormData(event.currentTarget)) {
          if (typeof value === "string" && value.trim()) next.set(key, value.trim());
        }
        setQuery(next.toString());
        reload();
      }}>
        <label>Поиск заказов <input name="search" type="search" maxLength={100} /></label>
        <label>Статус <select name="status"><option value="">Все статусы</option><StatusOptions /></select></label>
        <label>Площадка <input name="platform" list="order-platforms" maxLength={80} /></label>
        <button disabled={loading}>Найти</button>
      </form>
      <datalist id="order-platforms">{platforms.map((platform) => <option key={platform} value={platform} />)}</datalist>
      <div className={common.actions}>
        <button type="button" aria-pressed={compact} onClick={() => setCompact(!compact)}>Компактный список</button>
        <OrderExcel url={url} query={query} canEdit={canEdit} onImported={reload} />
        {canEdit && <IconAction icon="add" label="Новый заказ" aria-haspopup="dialog" onClick={(event) => {
          trigger.current = event.currentTarget;
          setSelected(null);
        }} />}
      </div>
    </div>
    <div className={styles.results} role="region" aria-label="Реестр заказов" tabIndex={0}>
      {loading && <p role="status">Загружаем заказы…</p>}
      {error && <><p role="alert">{error}</p><button type="button" onClick={reload}>Обновить</button></>}
      {!loading && !error && !page?.items.length && <p>Заказы не найдены.</p>}
      {page?.items.length && !compact ? <table className={styles.table} aria-label="Заказы">
        <thead><tr>{["Заказ", "Площадка", "Статус", "Дата", "Стоимость"].map((heading) =>
          <th key={heading} scope="col">{heading}</th>)}</tr></thead>
        <tbody>{page.items.map((item) => <tr key={item.id}>
          <td>{orderButton(item)}</td><td>{item.platform}</td><td>{statuses[item.status]}</td>
          <td><OrderDate item={item} /></td>
          <td>{item.quoted_amount == null ? "—" : `${item.quoted_amount} ${item.currency}`}</td>
        </tr>)}</tbody>
      </table> : null}
      {page?.items.length ? <ul className={styles.rows} data-compact={compact} aria-label="Список заказов">
        {page.items.map((item) => <li key={item.id}>
          {orderButton(item)}
          <span>{item.platform}</span><span>{statuses[item.status]}</span>
          <OrderDate item={item} />
          {item.quoted_amount != null && <span>{item.quoted_amount} {item.currency}</span>}
        </li>)}
      </ul> : null}
      {page?.next_cursor && <button type="button" disabled={loading}
        onClick={() => { if (page.next_cursor) void more(page.next_cursor); }}>Ещё заказы</button>}
    </div>
    {selected !== undefined && <OrderDialog url={url} workspaceId={workspaceId} id={selected} canEdit={canEdit}
      onClose={close} onSaved={() => { close(); reload(); }} />}
  </div>;
}

function OrderDialog({ url, workspaceId, id, canEdit, onClose, onSaved }: {
  url: string; workspaceId: string; id: string | null; canEdit: boolean; onClose: () => void; onSaved: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const creation = useRef<{ payload: string; key: string } | null>(null);
  const [base, setBase] = useState<Order>();
  const [draft, setDraft] = useState(empty);
  const [date, setDate] = useState("");
  const [loading, setLoading] = useState(Boolean(id));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [history, setHistory] = useState<History>();
  const [historyError, setHistoryError] = useState("");
  const [historyBusy, setHistoryBusy] = useState(false);
  const [projectId, setProjectId] = useState("");
  const endpoint = id ? `${url}/${encodeURIComponent(id)}` : url;

  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);

  useEffect(() => {
    if (!id) return;
    const request = new AbortController();
    void json<Order>(endpoint, { signal: request.signal }).then((order) => {
      if (request.signal.aborted) return;
      setBase(order);
      setDraft(fieldsOf(order));
      setDate(order.source_at ? localDateTime(order.source_at) : "");
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [endpoint, id]);

  async function convert() {
    if (!base || busy) return;
    setBusy(true);
    setError("");
    try {
      const projectUrl = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/projects/from-order/${base.id}`;
      const project = await write<components["schemas"]["Project"]>(projectUrl, undefined, "POST");
      setProjectId(project.id);
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function loadHistory(after?: number) {
    setHistoryBusy(true);
    setHistoryError("");
    try {
      const next = await json<History>(`${endpoint}/history${after ? `?after=${after}` : ""}`);
      setHistory((previous) => after && previous ? { ...next, items: [...previous.items, ...next.items] } : next);
    } catch (failure) { setHistoryError(workspaceErrorMessage(failure)); }
    finally { setHistoryBusy(false); }
  }

  async function reload() {
    setBusy(true);
    try {
      const current = await json<Order>(endpoint);
      const currentFields = fieldsOf(current);
      // Preserve edits from this form and adopt the current values of untouched fields.
      const edited = base ? Object.fromEntries(Object.entries(draft).filter(([field, value]) =>
        value !== base[field as keyof Input],
      )) : {};
      setDraft({ ...currentFields, ...edited });
      if (!base || date === (base.source_at ? localDateTime(base.source_at) : "")) {
        setDate(current.source_at ? localDateTime(current.source_at) : "");
      }
      setBase(current);
      setConflict(false);
      setError("");
      if (history) void loadHistory();
    } catch (failure) { setError(workspaceErrorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canEdit || busy || conflict) return;
    const sourceAt = date ? eventInstant(date, base?.source_at ?? undefined) : null;
    if (date && !sourceAt) { setError("Проверьте местную дату и время."); return; }
    const payload: Input = { ...draft, source_at: sourceAt };
    const fingerprint = JSON.stringify(payload);
    if (!id && creation.current?.payload !== fingerprint) creation.current = { payload: fingerprint, key: crypto.randomUUID() };
    setBusy(true);
    setError("");
    try {
      await write<Order>(endpoint, payload, id ? "PATCH" : "POST", id
        ? { "If-Match": `"${base?.version}"` } : { "Idempotency-Key": creation.current?.key ?? "" });
      onSaved();
    } catch (failure) {
      setConflict(Boolean(id) && failure instanceof WorkspaceApiError && failure.status === 409);
      setError(workspaceErrorMessage(failure));
    } finally { setBusy(false); }
  }

  const readonly = !canEdit || busy;
  return <dialog ref={dialog} aria-labelledby="order-title" onCancel={(event) => {
    event.preventDefault();
    if (!busy) onClose();
  }}>
    <div className={styles.dialogHead}>
      <h2 id="order-title">{id ? "Заказ" : "Новый заказ"}</h2>
      <IconAction icon="close" label="Закрыть заказ" disabled={busy} onClick={onClose} />
    </div>
    {loading && <p role="status">Загружаем заказ…</p>}
    {error && <p role="alert">{error}</p>}
    {base && id && <div className={common.actions}>
      <a href={`#ai/order/${id}`}>Диалоги заказа</a>
      {canEdit && (projectId ? <a href={`#projects/${projectId}`}>Открыть связанный проект</a>
        : <IconAction icon="child" label="Создать проект из сохранённого заказа"
          disabled={busy || conflict} onClick={() => void convert()} />)}
    </div>}
    {(conflict || (id && !loading && !base)) &&
      <button type="button" disabled={busy} onClick={() => void reload()}>Загрузить текущую версию</button>}
    {(!id || base) && <form className={common.editor} onSubmit={submit}>
      <label>Название <input required maxLength={200} value={draft.title} readOnly={readonly}
        onChange={(event) => setDraft({ ...draft, title: event.target.value })} /></label>
      <div className={styles.fields}>
        <label>Площадка <input required list="order-platforms" maxLength={80} value={draft.platform} readOnly={readonly}
          onChange={(event) => setDraft({ ...draft, platform: event.target.value })} /></label>
        <label>Статус <select value={draft.status} disabled={readonly} onChange={(event) => {
          const value = event.target.value;
          if (Object.hasOwn(statuses, value)) setDraft({ ...draft, status: value as Status });
        }}><StatusOptions /></select></label>
        <label>Дата и время источника <input type="datetime-local" value={date} readOnly={readonly}
          onChange={(event) => setDate(event.target.value)} /></label>
        <label>Ссылка <input type="url" maxLength={2048} value={draft.source_url ?? ""} readOnly={readonly}
          onChange={(event) => setDraft({ ...draft, source_url: event.target.value || null })} /></label>
      </div>
      {base?.source_url && /^https?:\/\//i.test(base.source_url) &&
        <a href={base.source_url} target="_blank" rel="noreferrer">Открыть источник</a>}
      {Object.entries(textFields).map(([key, label]) => {
        const field = key as keyof typeof textFields;
        return <label key={field}>{label}<textarea value={draft[field] ?? ""} readOnly={readonly}
          maxLength={field === "description" ? 50000 : 20000}
          onChange={(event) => setDraft({ ...draft, [field]: event.target.value })} /></label>;
      })}
      <div className={styles.fields}>
        {Object.entries(amountFields).map(([key, label]) => {
          const field = key as keyof typeof amountFields;
          return <label key={field}>{label}<input inputMode="decimal" pattern="[0-9]{1,14}([.][0-9]{1,4})?"
            value={draft[field] ?? ""} readOnly={readonly}
            onChange={(event) => setDraft({ ...draft, [field]: event.target.value.replace(",", ".") || null })} /></label>;
        })}
        <label>Валюта <input required pattern="[A-Z]{3}" maxLength={3} value={draft.currency} readOnly={readonly}
          onChange={(event) => setDraft({ ...draft, currency: event.target.value.toUpperCase() })} /></label>
      </div>
      {canEdit && <button disabled={busy || conflict}>Сохранить заказ</button>}
    </form>}
    {id && base && <section>
      <h3>История статусов</h3>
      {historyError && <p role="alert">{historyError}</p>}
      {!history && <button disabled={historyBusy} type="button" onClick={() => void loadHistory()}>Показать историю</button>}
      {history?.items.length ? <ul className={common.items}>{history.items.map((item) => <li key={item.version}>
        <time dateTime={item.changed_at}>{formatDate.format(new Date(item.changed_at))}</time>
        <p>{item.previous_status && `${statuses[item.previous_status]} → `}{statuses[item.status]}</p>
      </li>)}</ul> : null}
      {history?.next_cursor && <button disabled={historyBusy} type="button"
        onClick={() => void loadHistory(history.next_cursor ?? undefined)}>Ещё переходы</button>}
    </section>}
    {id && base && <Attachments root={url.slice(0, -"/orders".length)} kind="order" id={id} canEdit={canEdit} />}
  </dialog>;
}
