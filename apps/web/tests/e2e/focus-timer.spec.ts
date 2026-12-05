import { expect, test } from "@playwright/test";
import type { components } from "@synapsex/api-client";

type Session = components["schemas"]["FocusSession"];

test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

test("starts a linked timer, restores the paused session and finishes", async ({ page }) => {
  const task = { id: "task", title: "Подготовить отчёт" };
  await page.route("**/api/v1/workspaces/example", (route) =>
    route.fulfill({ json: { name: "Планирование", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route("**/api/v1/workspaces/example/tasks/today?*", (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route("**/api/v1/workspaces/example/tasks/options?open_only=true", (route) =>
    route.fulfill({ json: { items: [task], next_cursor: null } }));
  let session: Session | null = null;
  await page.route("**/api/v1/workspaces/example/focus", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: session });
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    expect(route.request().postDataJSON()).toEqual({ kind: "focus", minutes: 2, task_id: task.id });
    session = {
      id: "focus-1", kind: "focus", started_at: "2026-12-05T05:00:00Z", ended_at: null,
      planned_seconds: 120, elapsed_ms: 0, status: "running", task_id: task.id, task_title: task.title,
      version: 1,
    };
    return route.fulfill({ status: 201, json: session });
  });
  await page.route("**/api/v1/workspaces/example/focus/focus-1", (route) => {
    if (!session) throw new Error("Missing test session");
    const body: components["schemas"]["FocusCommand"] = route.request().postDataJSON();
    expect(route.request().headers()["if-match"]).toBe(`"${session.version}"`);
    const status = { pause: "paused", resume: "running", finish: "finished" } as const;
    session = { ...session, status: status[body.action], elapsed_ms: 12_000, version: session.version + 1 };
    return route.fulfill({ json: session });
  });
  await page.goto("/workspace/example");
  const toggle = page.getByRole("button", { name: "Фокус", exact: true });
  await toggle.click();
  const dialog = page.getByRole("dialog", { name: "Фокус и Pomodoro" });
  await dialog.getByLabel("Длительность, мин").fill("2");
  await dialog.getByLabel("Задача").selectOption(task.id);
  await dialog.getByRole("button", { name: "Запустить" }).click();
  await expect(dialog.getByText(task.title, { exact: false })).toBeVisible();
  await dialog.getByRole("button", { name: "Пауза" }).click();
  await expect(dialog.getByRole("timer")).toHaveText("01:48");
  await page.reload();
  await toggle.click();
  await expect(dialog.getByText("На паузе")).toBeVisible();
  await expect(dialog.getByRole("timer")).toHaveText("01:48");
  await dialog.getByRole("button", { name: "Продолжить" }).click();
  await expect(dialog.getByText("Идёт отсчёт")).toBeVisible();
  await dialog.getByRole("button", { name: "Завершить сессию" }).click();
  await expect(dialog.getByText("Сессия завершена. Фактическое время 00:12.")).toBeVisible();
  await dialog.getByRole("button", { name: "Закрыть" }).click();
  await expect(toggle).toBeFocused();
});
