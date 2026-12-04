import { expect, test } from "@playwright/test";

test("retries inbox creation and rejects a stale edit from the browser origin", async ({ request, baseURL }) => {
  const email = process.env.SYNAPSEX_E2E_IDENTITY_EMAIL;
  const password = process.env.SYNAPSEX_E2E_IDENTITY_PASSWORD;
  if (!baseURL || !email || !password) {
    test.skip(true, "Requires a synthetic account on a migrated database.");
    return;
  }
  const origin = new URL(baseURL).origin;
  const loggedIn = await request.post("/api/v1/session", { data: { email, password }, headers: { Origin: origin } });
  expect(loggedIn.status()).toBe(204);
  const session = await (await request.get("/api/v1/session")).json();
  const headers = { Origin: origin, "X-CSRF-Token": session.csrf_token };
  try {
    const [workspace] = await (await request.get("/api/v1/workspaces")).json();
    const url = `/api/v1/workspaces/${workspace.id}/inbox`;
    const options = {
      data: { body: "Synthetic inbox acceptance record" },
      headers: { ...headers, "Idempotency-Key": crypto.randomUUID() },
    };
    const created = await request.post(url, options);
    expect(created.status()).toBe(201);
    const replay = await request.post(url, options);
    expect(replay.status()).toBe(201);
    expect(await replay.json()).toEqual(await created.json());
    const path = created.headers().location;
    const edit = { headers: { ...headers, "If-Match": created.headers().etag }, data: { body: "Edited" } };
    expect((await request.patch(path, edit)).status()).toBe(200);
    const stale = await request.patch(path, edit);
    expect(stale.status()).toBe(409);
    expect((await stale.json()).code).toBe("version_conflict");
  } finally {
    expect((await request.delete("/api/v1/session", { headers })).status()).toBe(204);
  }
});

test("saves a quick entry, retains it after reload and lets a user resolve a stale edit", async ({ page, context, baseURL }) => {
  const email = process.env.SYNAPSEX_E2E_IDENTITY_EMAIL;
  const password = process.env.SYNAPSEX_E2E_IDENTITY_PASSWORD;
  if (!baseURL || !email || !password) {
    test.skip(true, "Requires a synthetic account on a migrated database.");
    return;
  }
  const origin = new URL(baseURL).origin;
  const request = context.request;
  const login = await request.post("/api/v1/session", { data: { email, password }, headers: { Origin: origin } });
  expect(login.status()).toBe(204);
  const session = await (await request.get("/api/v1/session")).json();
  const headers = { Origin: origin, "X-CSRF-Token": session.csrf_token };
  try {
    const [workspace] = await (await request.get("/api/v1/workspaces")).json();
    const body = `Synthetic quick entry ${crypto.randomUUID()}`;
    await page.goto(`/workspace/${workspace.id}`);
    await page.getByRole("button", { name: "+ Добавить" }).click();
    await page.getByRole("textbox", { name: "Текст", exact: true }).fill(body);
    await page.getByRole("button", { name: "Сохранить" }).click();
    await expect(page.getByRole("heading", { name: "Входящие" })).toBeVisible();
    const row = page.getByRole("listitem").filter({ hasText: body });
    await expect(row).toBeVisible();
    await page.reload();
    await row.getByRole("button", { name: "Изменить" }).click();
    await row.getByRole("textbox").fill(`${body} edited`);
    const url = `/api/v1/workspaces/${workspace.id}/inbox`;
    const records = (await (await request.get(url)).json()).items;
    const record = records.find((item: { body: string }) => item.body === body);
    expect(await request.patch(`${url}/${record.id}`, {
      headers: { ...headers, "If-Match": '"1"' }, data: { body: `${body} from another tab` },
    })).toBeOK();
    await row.getByRole("button", { name: "Сохранить" }).click();
    await expect(row.getByRole("alert")).toBeVisible();
    await row.getByRole("button", { name: "Загрузить текущую версию" }).click();
    await expect(row.getByRole("textbox")).toHaveValue(`${body} edited`);
    await row.getByRole("button", { name: "Сохранить" }).click();
    await expect(page.getByText(`${body} edited`, { exact: true })).toBeVisible();
    await row.getByRole("button", { name: "Создать задачу" }).click();
    await row.getByRole("link", { name: "Сегодня" }).click();
    const task = page.getByRole("listitem").filter({ hasText: body });
    await expect(task).toBeVisible();
    const inspector = page.getByRole("complementary", { name: "Детали задачи" });
    await task.getByRole("button", { name: `${body} edited`, exact: true }).click();
    await inspector.getByText("Источник", { exact: true }).click();
    await expect(inspector.getByText(`${body} edited`, { exact: true }).last()).toBeVisible();
    await inspector.getByRole("button", { name: "Перенести" }).click();
    await inspector.getByLabel("Срок").fill("2000-01-01");
    await inspector.getByRole("button", { name: "Сохранить срок" }).click();
    await expect(page.getByRole("heading", { name: "Просрочено" })).toBeVisible();
    await task.getByRole("button", { name: "Завершить" }).click();
    await expect(task).toHaveCount(0);
    await page.getByRole("button", { name: "+ Добавить" }).click();
    await page.getByLabel("Тип записи").selectOption("link");
    const source = `https://example.test/${crypto.randomUUID()}`;
    await page.getByRole("textbox", { name: "Ссылка" }).fill(source);
    await page.getByRole("button", { name: "Сохранить" }).click();
    const linkRow = page.getByRole("listitem").filter({ hasText: source });
    await expect(linkRow.getByRole("link", { name: source })).toHaveAttribute("href", source);
    await linkRow.getByRole("button", { name: "Создать задачу" }).click();
    await linkRow.getByRole("link", { name: "Сегодня" }).click();
    await page.getByRole("button", { name: source, exact: true }).click();
    const linkedTask = inspector;
    await linkedTask.getByText("Источник", { exact: true }).click();
    await expect(linkedTask.getByRole("link", { name: source })).toHaveAttribute("href", source);
    await linkedTask.getByRole("button", { name: "Изменить задачу" }).click();
    const newTitle = `Task ${crypto.randomUUID()}`;
    await linkedTask.getByLabel("Заголовок").fill(newTitle);
    await linkedTask.getByLabel("Описание").fill("Revised synthetic details");
    await linkedTask.getByLabel("Приоритет").selectOption("high");
    await linkedTask.getByLabel("Оценка в минутах").fill("45");
    await linkedTask.getByLabel("Дата начала").fill("2000-01-01");
    await linkedTask.getByLabel("Теги через запятую").fill("Work, design, work");
    await linkedTask.getByLabel("Родительская задача").selectOption({ label: `${body} edited` });
    const today = await (await request.get(`/api/v1/workspaces/${workspace.id}/tasks/today?day=2100-01-01`)).json();
    const linkedRecord = today.items.find((item: { source_url: string }) => item.source_url === source);
    expect(await request.patch(`/api/v1/workspaces/${workspace.id}/tasks/${linkedRecord.id}/details`, {
      headers: { ...headers, "If-Match": '"1"' },
      data: { title: "Concurrent title", description: "", priority: "normal", estimate_seconds: null },
    })).toBeOK();
    await linkedTask.getByRole("button", { name: "Сохранить задачу" }).click();
    await expect(linkedTask.getByRole("alert")).toBeVisible();
    await linkedTask.getByRole("button", { name: "Загрузить текущую версию" }).click();
    await expect(linkedTask.getByLabel("Заголовок")).toHaveValue(newTitle);
    await linkedTask.getByRole("button", { name: "Сохранить задачу" }).click();
    const changedTask = page.getByRole("listitem").filter({ hasText: newTitle });
    await expect(inspector.getByText("Высокий приоритет · 45 мин.")).toBeVisible();
    await expect(inspector.getByText(`Родительская задача: ${body} edited`)).toBeVisible();
    await expect(inspector.getByText("Теги: design, work")).toBeVisible();
    await expect(page.getByRole("heading", { name: "На сегодня" })).toBeVisible();
    await page.getByLabel("Приоритет задач").selectOption("low");
    await expect(changedTask).toHaveCount(0);
    await page.getByLabel("Приоритет задач").selectOption("high");
    await expect(changedTask).toBeVisible();
    await page.getByLabel("Фильтр по тегу").fill("other");
    await page.getByRole("button", { name: "Применить тег" }).click();
    await expect(changedTask).toHaveCount(0);
    await page.getByLabel("Фильтр по тегу").fill("WORK");
    await page.getByRole("button", { name: "Применить тег" }).click();
    await expect(changedTask).toBeVisible();
    await page.reload();
    await changedTask.getByRole("button", { name: newTitle }).click();
    await inspector.getByText("Источник", { exact: true }).click();
    await expect(inspector.getByRole("link", { name: source })).toHaveAttribute("href", source);
    await page.goto(`/workspace/${workspace.id}#tasks`);
    await expect(page.getByRole("heading", { name: "Задачи", exact: true })).toBeVisible();
    await page.getByLabel("Сортировка").selectOption("due");
    const firstTask = page.getByRole("listitem").filter({
      has: page.getByRole("checkbox", { name: `Выбрать ${body} edited`, exact: true }),
    });
    const secondTask = page.getByRole("listitem").filter({
      has: page.getByRole("checkbox", { name: `Выбрать ${newTitle}`, exact: true }),
    });
    await firstTask.getByRole("checkbox").check();
    await secondTask.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Архивировать выбранные" }).click();
    await expect(firstTask).toHaveCount(0);
    await expect(secondTask).toHaveCount(0);
    await page.getByRole("button", { name: "Архив", exact: true }).click();
    await firstTask.getByRole("checkbox").check();
    await secondTask.getByRole("checkbox").check();
    await expect(secondTask.getByRole("button", { name: "Изменить задачу" })).toHaveCount(0);
    await page.getByRole("button", { name: "Восстановить выбранные" }).click();
    await expect(secondTask).toHaveCount(0);
    await page.getByRole("button", { name: "Архив", exact: true }).click();
    await expect(firstTask).toContainText("Выполнена");
    await expect(secondTask).toBeVisible();
  } finally {
    expect((await request.delete("/api/v1/session", { headers })).status()).toBe(204);
  }
});
