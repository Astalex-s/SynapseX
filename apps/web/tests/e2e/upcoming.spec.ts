import { expect, test } from "@playwright/test";

test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, timezoneId: "Asia/Yekaterinburg" });

test("groups future tasks and preserves a reschedule draft when saving fails", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-12-03T22:00:00Z"));
  const task = {
    id: "first", title: "Подготовить материалы", status: "open", priority: "normal", tags: [], version: 1,
    start_date: "2026-12-05", due_date: "2026-12-06",
  };
  const nextTask = { ...task, id: "second", title: "Проверить материалы", start_date: null };
  await page.route("**/api/v1/workspaces/example", (route) => route.fulfill({ json: { name: "Планирование", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route("**/api/v1/workspaces/example/tasks/upcoming?*", (route) => {
    const query = new URL(route.request().url()).searchParams;
    expect(query.get("day")).toBe("2026-12-04");
    const nextPage = query.has("after");
    if (nextPage) expect(query.get("after")).toBe(task.id);
    return route.fulfill({ json: { items: nextPage ? [nextTask] : [task], next_cursor: nextPage ? null : task.id } });
  });
  let attempts = 0;
  await page.route("**/api/v1/workspaces/example/tasks/first", (route) => {
    expect(route.request().headers()["if-match"]).toBe('"1"');
    expect(route.request().postDataJSON().due_date).toBe("2026-12-07");
    if (++attempts === 1) return route.fulfill({ status: 503 });
    task.due_date = "2026-12-07";
    task.version = 2;
    return route.fulfill({ json: task });
  });

  await page.goto("/workspace/example#upcoming");
  await expect(page.getByRole("heading", { name: "Предстоящие" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "5 декабря 2026 г." })).toBeVisible();
  await page.getByRole("button", { name: "Показать ещё" }).click();
  await expect(page.getByRole("heading", { name: "6 декабря 2026 г." })).toBeVisible();
  await page.getByRole("button", { name: task.title }).click();
  const details = page.getByRole("complementary", { name: "Детали задачи" });
  await details.getByRole("button", { name: "Перенести" }).click();
  await details.getByLabel("Срок").fill("2026-12-07");
  await details.getByRole("button", { name: "Сохранить срок" }).click();
  await expect(details.getByRole("alert")).toContainText("Не удалось выполнить запрос");
  await expect(details.getByLabel("Срок")).toHaveValue("2026-12-07");
  await details.getByRole("button", { name: "Сохранить срок" }).click();
  await expect(details.getByText("2026-12-07", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "5 декабря 2026 г." })).toBeVisible();
});
