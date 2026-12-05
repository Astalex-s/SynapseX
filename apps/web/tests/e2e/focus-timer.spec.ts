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

test("keeps a correction draft after conflict and shows the journal", async ({ page }) => {
  const task = { id: "task", title: "Подготовить отчёт" };
  let session: Session = {
    id: "focus-1", kind: "focus", started_at: "2026-12-05T05:00:00Z",
    ended_at: "2026-12-05T05:01:00Z", planned_seconds: 60, elapsed_ms: 60_000,
    status: "finished", task_id: task.id, task_title: task.title, version: 1,
  };
  await page.route("**/api/v1/workspaces/example", (route) =>
    route.fulfill({ json: { name: "Планирование", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route("**/api/v1/workspaces/example/tasks/today?*", (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route("**/api/v1/workspaces/example/tasks/options?open_only=true", (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route("**/api/v1/workspaces/example/focus", (route) => route.fulfill({ json: session }));
  await page.route("**/focus/history", (route) => route.fulfill({ json: { items: [session], next_cursor: null } }));
  await page.route("**/focus/focus-1", (route) => route.fulfill({ json: session }));
  await page.route("**/focus/focus-1/corrections", (route) => {
    if (route.request().method() === "GET") {
      return route.fulfill({ json: { next_cursor: null, items: session.version === 3 ? [{
        version: 3, previous_ms: 75_000, corrected_seconds: 90, changed_at: "2026-12-05T05:05:00Z",
      }] : [] } });
    }
    expect(route.request().postDataJSON()).toEqual({ seconds: 90 });
    if (session.version === 1) {
      expect(route.request().headers()["if-match"]).toBe('"1"');
      session = { ...session, version: 2, corrected_seconds: 75 };
      return route.fulfill({ status: 409 });
    }
    expect(route.request().headers()["if-match"]).toBe('"2"');
    session = { ...session, version: 3, corrected_seconds: 90 };
    return route.fulfill({ json: session });
  });
  await page.goto("/workspace/example");
  await page.getByRole("button", { name: "Фокус", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Фокус и Pomodoro" });
  await dialog.getByRole("button", { name: "История сессий" }).click();
  await dialog.getByRole("button", { name: "Скорректировать время" }).click();
  const value = dialog.getByLabel("Фактическое время, с");
  await value.fill("90");
  const save = dialog.getByRole("button", { name: "Сохранить время" });
  await save.click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(save).toBeDisabled();
  await dialog.getByRole("button", { name: "Загрузить текущую версию" }).click();
  await expect(value).toHaveValue("90");
  await save.click();
  await expect(dialog.getByText("1 мин 15 с → 1 мин 30 с")).toBeVisible();
  await expect(dialog.getByText("По таймеру · 1 мин 0 с")).toBeVisible();
  await expect(dialog.getByText("Сессия завершена. Фактическое время 01:30.")).toBeVisible();
});
