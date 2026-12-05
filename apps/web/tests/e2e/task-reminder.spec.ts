import { expect, test } from "@playwright/test";

test.use({ viewport: { width: 390, height: 844 }, timezoneId: "Asia/Yekaterinburg", hasTouch: true });

test("saves a reminder after a connection error and opens delivered notifications", async ({ page }) => {
  const task = { id: "task", workspace_id: "example", title: "Подготовить отчёт", description: "",
    priority: "normal", status: "open", tags: [], version: 1 };
  await page.route("**/api/v1/workspaces/example", (route) =>
    route.fulfill({ json: { name: "Планирование", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route("**/api/v1/workspaces/example/tasks/today?*", (route) =>
    route.fulfill({ json: { items: [task], next_cursor: null } }));
  let attempts = 0;
  const instant = "2026-12-06T04:30:00.000Z";
  await page.route("**/api/v1/workspaces/example/tasks/task/reminder", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { scheduled_at: null } });
    expect(route.request().method()).toBe("PUT");
    expect(route.request().postDataJSON()).toEqual({ scheduled_at: instant });
    if (++attempts === 1) return route.abort("connectionreset");
    return route.fulfill({ json: { scheduled_at: instant } });
  });
  await page.route("**/api/v1/workspaces/example/notifications", (route) =>
    route.fulfill({ json: { items: [{ id: task.id, task_id: task.id, event_id: null, title: task.title,
      scheduled_at: instant, delivered_at: instant }], next_cursor: null } }));

  await page.goto("/workspace/example");
  await page.getByRole("button", { name: task.title }).click();
  const details = page.getByRole("complementary", { name: "Детали задачи" });
  await details.getByRole("button", { name: "Напоминание о задаче" }).click();
  const input = details.getByLabel("Дата и время напоминания");
  await input.fill("2026-12-06T09:30");
  await details.getByRole("button", { name: "Сохранить напоминание" }).click();
  await expect(details.getByRole("alert")).toBeVisible();
  await expect(input).toHaveValue("2026-12-06T09:30");
  await details.getByRole("button", { name: "Сохранить напоминание" }).click();
  await expect(details.getByText("Напоминание сохранено.")).toBeVisible();
  await details.getByRole("button", { name: "Закрыть детали задачи" }).click();
  const trigger = page.getByRole("button", { name: "Уведомления", exact: true });
  await trigger.click();
  const dialog = page.getByRole("dialog", { name: "Уведомления" });
  await expect(dialog.getByText(task.title)).toBeVisible();
  await dialog.getByRole("button", { name: "Закрыть" }).click();
  await expect(trigger).toBeFocused();
});
