import { useEffect, useState } from "react";
import type { components } from "@synapsex/api-client";
import { json, WorkspaceApiError, workspaceErrorMessage, write } from "../../shared/workspace-api";
import { eventInstant, localDateTime, localMidnight } from "./event-time";

export type CalendarEvent = components["schemas"]["CalendarEvent"];
export type EventInput = components["schemas"]["EventInput"];
export type EventDetails = components["schemas"]["EventDetails"];
type EventPage = components["schemas"]["CalendarEventPage"];

export function useCalendarEvents(workspaceId: string, start: string, end: string) {
  const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/calendar/events`;
  const query = new URLSearchParams({ start: localMidnight(start), end: localMidnight(end) });
  const listUrl = `${url}?${query}`;
  const [events, setEvents] = useState<CalendarEvent[]>([]);
  const [after, setAfter] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [refresh, setRefresh] = useState(0);

  function reload() {
    setError("");
    setLoading(true);
    setRefresh((value) => value + 1);
  }

  useEffect(() => {
    const request = new AbortController();
    void json<EventPage>(listUrl, { signal: request.signal }).then((page) => {
      if (request.signal.aborted) return;
      setEvents(page.items);
      setAfter(page.next_cursor ?? null);
    }).catch((failure: unknown) => {
      if (!request.signal.aborted) setError(workspaceErrorMessage(failure));
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [listUrl, refresh]);

  async function more() {
    if (!after || busy || loading) return;
    setBusy(true);
    setError("");
    try {
      const page = await json<EventPage>(`${listUrl}&after=${encodeURIComponent(after)}`);
      // An event may have moved between page requests. Keep one entry per identifier.
      setEvents((current) => [...new Map([...current, ...page.items].map((event) => [event.id, event])).values()]);
      setAfter(page.next_cursor ?? null);
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function save(payload: EventInput, entry: CalendarEvent | null, key: string) {
    try {
      if (entry) {
        await write<CalendarEvent>(`${url}/${entry.series?.id ?? entry.id}`, payload, "PATCH", { "If-Match": `"${entry.version}"` });
      } else {
        await write<CalendarEvent>(url, payload, "POST", { "Idempotency-Key": key });
      }
    } catch (failure) {
      // Refresh the list so reopening an outdated event gives the current version.
      if (failure instanceof WorkspaceApiError && failure.status === 409) reload();
      throw failure;
    }
    setStatus(entry?.series ? "Серия обновлена." : entry ? "Событие обновлено." : "Событие добавлено.");
    reload();
  }

  async function move(entry: CalendarEvent, day: string) {
    if (busy || loading) return;
    setError("");
    setStatus("");
    const startsAt = eventInstant(day + localDateTime(entry.starts_at).slice(10));
    if (!startsAt) {
      setError("Это время недоступно в выбранный день. Укажите другое время в карточке события.");
      return;
    }
    const duration = Date.parse(entry.ends_at) - Date.parse(entry.starts_at);
    const endsAt = new Date(Date.parse(startsAt) + duration).toISOString();
    setBusy(true);
    try {
      const replacement = { title: entry.title, starts_at: startsAt, ends_at: endsAt };
      if (entry.series) await saveOccurrence(entry, replacement);
      else await save(replacement, entry, "");
    } catch (failure) {
      setError(workspaceErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function saveOccurrence(entry: CalendarEvent, replacement: EventDetails | null) {
    await changeSeriesScope(entry, "occurrence", replacement);
  }

  async function saveFuture(entry: CalendarEvent, replacement: EventInput) {
    await changeSeriesScope(entry, "future", replacement);
  }

  async function changeSeriesScope(entry: CalendarEvent, scope: "occurrence" | "future", replacement: EventDetails | null) {
    if (!entry.series) throw new Error("Missing series for occurrence update");
    try {
      await write<CalendarEvent>(
        `${url}/${entry.series.id}/${scope}`,
        { original_starts_at: entry.series.original_starts_at, replacement },
        "PATCH",
        { "If-Match": `"${entry.version}"` },
      );
    } catch (failure) {
      if (failure instanceof WorkspaceApiError && failure.status === 409) reload();
      throw failure;
    }
    setStatus(scope === "future" ? "Этот и следующие повторы обновлены." :
      replacement ? "Повтор обновлён." : "Повтор пропущен.");
    reload();
  }

  return { events, after, loading, busy, error, status, reload, more, save, move, saveOccurrence, saveFuture };
}
