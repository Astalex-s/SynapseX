import { expect, test } from "@playwright/test";

test.use({ viewport: { width: 1440, height: 900 }, timezoneId: "America/New_York" });

test("shows day, week and month, and moves a task by mouse and by form", async ({ page }) => {
  // March includes the DST transition in this browser zone.
  await page.clock.setFixedTime(new Date("2026-03-08T16:00:00Z"));
  const task = {
    id: "scheduled", title: "Подготовить отчёт", status: "open", priority: "normal", tags: [], version: 1,
    start_date: "2026-03-08", due_date: "2026-03-10",
  };
  await page.route("**/api/v1/workspaces/example", (route) => route.fulfill({ json: { name: "Планирование", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route("**/api/v1/workspaces/example/calendar/events?*", (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route("**/api/v1/workspaces/example/tasks/calendar?*", (route) => {
    const query = new URL(route.request().url()).searchParams;
    const start = query.get("start") ?? "";
    const end = query.get("end") ?? "";
    const items = [task.start_date, task.due_date].some((day) => day >= start && day < end) ? [task] : [];
    return route.fulfill({ json: { items, next_cursor: null } });
  });
  await page.route("**/api/v1/workspaces/example/tasks/scheduled", (route) => {
    expect(route.request().headers()["if-match"]).toBe(`"${task.version}"`);
    const date = route.request().postDataJSON().due_date;
    expect(route.request().method()).toBe("PATCH");
    expect(date).toBe(task.version === 1 ? "2026-03-12" : "2026-03-08");
    task.due_date = date;
    task.version++;
    return route.fulfill({ json: task });
  });
  const loadPeriod = (start: string, end: string) => page.waitForRequest((request) => {
    const url = new URL(request.url());
    return url.pathname.endsWith("/tasks/calendar") &&
      url.searchParams.get("start") === start && url.searchParams.get("end") === end;
  });
  await Promise.all([loadPeriod("2026-03-02", "2026-03-09"), page.goto("/workspace/example#calendar")]);
  const grid = page.getByRole("list", { name: "Дни календаря" });
  await expect(grid.getByRole("button", { name: /Подготовить отчёт Начало/ })).toBeVisible();
  await Promise.all([loadPeriod("2026-03-08", "2026-03-09"), page.getByRole("button", { name: "День", exact: true }).click()]);
  await expect(grid.locator(":scope > li")).toHaveCount(1);
  await Promise.all([loadPeriod("2026-02-23", "2026-04-06"), page.getByRole("button", { name: "Месяц", exact: true }).click()]);
  await expect(grid.locator(":scope > li")).toHaveCount(42);
  const due = grid.getByRole("button", { name: /Подготовить отчёт Срок/ });
  const target = grid.locator(":scope > li").filter({ has: page.locator('time[datetime="2026-03-12"]') });
  await due.dragTo(target);
  await expect(target.getByRole("button", { name: /Подготовить отчёт Срок/ })).toBeVisible();

  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 320, height: 640 });
  const selected = target.getByRole("button", { name: /Подготовить отчёт Срок/ });
  await selected.press("Enter");
  const details = page.getByRole("complementary", { name: "Детали задачи" });
  await details.getByRole("button", { name: "Перенести" }).click();
  await details.getByLabel("Срок").fill("2026-03-08");
  await details.getByRole("button", { name: "Сохранить срок" }).click();
  await expect(details.getByText("2026-03-08", { exact: true }).first()).toBeVisible();
  await details.getByRole("button", { name: "Закрыть детали задачи" }).click();
  await expect(page.getByRole("region", { name: "Список задач" })).toBeFocused();
  await expect(grid.getByRole("button", { name: /Подготовить отчёт Начало и срок/ })).toBeVisible();
  await Promise.all([loadPeriod("2026-03-30", "2026-05-04"), page.getByRole("button", { name: "Следующий период" }).click()]);
  await expect(page.getByText("В этом периоде нет задач и событий.")).toBeVisible();
  await Promise.all([loadPeriod("2026-02-23", "2026-04-06"), page.getByRole("button", { name: "Сегодня", exact: true }).click()]);
  await expect(grid.getByRole("button", { name: /Подготовить отчёт Начало и срок/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
});
