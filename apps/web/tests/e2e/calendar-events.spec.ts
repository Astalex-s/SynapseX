import { expect, test } from "@playwright/test";
import type { components } from "@synapsex/api-client";

type CalendarEvent = components["schemas"]["CalendarEvent"];
type EventInput = components["schemas"]["EventInput"];

test.use({ viewport: { width: 1440, height: 900 }, timezoneId: "America/New_York" });

test("retries event creation, preserves local time on drag, and supports editing on mobile", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-03-07T16:00:00Z"));
  await page.route("**/api/v1/workspaces/example", (route) => route.fulfill({ json: { name: "Планирование", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route("**/api/v1/workspaces/example/tasks/calendar?*", (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }));
  const keys: string[] = [];
  let event: CalendarEvent | undefined;
  await page.route(/\/api\/v1\/workspaces\/example\/calendar\/events(?:\?|$)/, (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { items: event ? [event] : [], next_cursor: null } });
    const draft: EventInput = route.request().postDataJSON();
    expect(draft.starts_at).toBe("2026-03-07T14:00:00.000Z");
    keys.push(route.request().headers()["idempotency-key"]);
    event = { ...draft, id: "sample-event", workspace_id: "example", version: 1 };
    if (keys.length === 1) return route.abort("connectionreset");
    return route.fulfill({ status: 201, json: event });
  });
  await page.route("**/calendar/events/sample-event", (route) => {
    const prior = event!;
    const changed: EventInput = route.request().postDataJSON();
    expect(route.request().headers()["if-match"]).toBe(`"${prior.version}"`);
    if (prior.version === 1) {
      expect(changed.starts_at).toBe("2026-03-08T13:00:00.000Z");
      expect(changed.ends_at).toBe("2026-03-08T14:00:00.000Z");
    }
    event = { ...prior, ...changed, version: prior.version + 1 };
    return route.fulfill({ json: event });
  });

  await page.goto("/workspace/example#calendar");
  await page.getByRole("button", { name: "Новое событие" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Название").fill("Планирование проекта");
  await dialog.getByRole("button", { name: "Сохранить событие" }).click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(dialog.getByLabel("Название")).toHaveValue("Планирование проекта");
  await dialog.getByRole("button", { name: "Сохранить событие" }).click();
  await expect(dialog).toBeHidden();
  expect(keys).toEqual([keys[0], keys[0]]);
  expect(keys[0]).toBeTruthy();

  const grid = page.getByRole("list", { name: "Дни календаря" });
  const eventButton = grid.getByRole("button", { name: /Планирование проекта 09:00/ });
  const nextDay = grid.locator(":scope > li").filter({ has: page.locator('time[datetime="2026-03-08"]') });
  await eventButton.dragTo(nextDay);
  const moved = nextDay.getByRole("button", { name: /Планирование проекта 09:00/ });
  await expect(moved).toBeVisible();
  await page.setViewportSize({ width: 320, height: 640 });
  await moved.press("Enter");
  await expect(dialog.getByLabel("Начало")).toHaveValue("2026-03-08T09:00");
  await dialog.getByLabel("Начало").fill("2026-03-08T02:30");
  await dialog.getByRole("button", { name: "Сохранить событие" }).click();
  await expect(dialog.getByRole("alert")).toContainText("местное время");
  await dialog.getByLabel("Начало").fill("2026-03-08T09:30");
  await dialog.getByRole("button", { name: "Сохранить событие" }).click();
  await expect(dialog).toBeHidden();
  await expect(nextDay.getByRole("button", { name: /Планирование проекта 09:30/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
});

test("creates a weekly series and edits its source from a later occurrence", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-03-07T16:00:00Z"));
  const seriesDate = { starts_at: "2026-03-07T14:00:00.000Z", ends_at: "2026-03-07T15:00:00.000Z" };
  let title = "Встреча команды";
  let created = false;
  const recurrence = { rrule: "FREQ=WEEKLY", time_zone: "America/New_York", until: "2026-04-04" };
  await page.route("**/api/v1/workspaces/example", (route) => route.fulfill({ json: { name: "Планирование", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route("**/api/v1/workspaces/example/tasks/calendar?*", (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(/\/api\/v1\/workspaces\/example\/calendar\/events(?:\?|$)/, (route) => {
    if (route.request().method() === "POST") {
      expect(route.request().postDataJSON()).toEqual({ title, ...seriesDate, recurrence });
      created = true;
      return route.fulfill({ status: 201, json: { id: "series", title, ...seriesDate, recurrence } });
    }
    return route.fulfill({ json: { items: created ? [{
      id: "occurrence", title, starts_at: "2026-03-14T13:00:00Z", ends_at: "2026-03-14T14:00:00Z",
      version: 1, recurrence, series: { id: "series", ...seriesDate },
    }] : [], next_cursor: null } });
  });
  await page.route("**/calendar/events/series", (route) => {
    expect(route.request().method()).toBe("PATCH");
    expect(route.request().headers()["if-match"]).toBe('"1"');
    title = "Планёрка команды";
    expect(route.request().postDataJSON()).toEqual({ title, ...seriesDate, recurrence });
    return route.fulfill({ json: { id: "series", title, ...seriesDate, recurrence, version: 2 } });
  });

  await page.goto("/workspace/example#calendar");
  await page.getByRole("button", { name: "Месяц", exact: true }).click();
  await page.getByRole("button", { name: "Новое событие" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Название").fill(title);
  await dialog.getByLabel("Повтор").selectOption("FREQ=WEEKLY");
  await dialog.getByLabel("Последний день повторов").fill("2026-04-04");
  await dialog.getByRole("button", { name: "Сохранить событие" }).click();
  await expect(dialog).toBeHidden();

  const occurrence = page.getByRole("button", { name: /Встреча команды 09:00.*Повтор/ });
  await occurrence.click();
  await expect(dialog.getByRole("heading", { name: "Серия событий" })).toBeVisible();
  await expect(dialog.getByLabel("Начало")).toHaveValue("2026-03-07T09:00");
  await dialog.getByLabel("Название").fill("Планёрка команды");
  await dialog.getByRole("button", { name: "Сохранить всю серию" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("button", { name: /Планёрка команды 09:00.*Повтор/ })).toBeVisible();
});
