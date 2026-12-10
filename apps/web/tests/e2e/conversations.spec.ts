import { expect, test } from "@playwright/test";

test("saves a personal dialogue and restores its history after reload", async ({ page }) => {
  const root = "**/api/v1/workspaces/example";
  const url = root + "/ai/conversations";
  const conversation = { id: "sample", title: "Рабочие идеи" };
  let created = false;
  const items: { id: string; position: number; body: string }[] = [];

  await page.route(root, (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(url, (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: {
      items: created ? [conversation] : [], next_cursor: null,
    } });
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    expect(route.request().postDataJSON()).toEqual({ title: conversation.title });
    created = true;
    return route.fulfill({ status: 201, json: conversation });
  });
  await page.route(url + "/sample/messages", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { items, next_cursor: null } });
    expect(route.request().headers()["x-csrf-token"]).toBe("synthetic");
    const body = route.request().postDataJSON().body as string;
    const message = { id: "message", position: 1, body };
    items.unshift(message);
    return route.fulfill({ status: 201, json: message });
  });

  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/workspace/example#ai");
  await page.getByLabel("Название диалога").fill(conversation.title);
  await page.getByRole("button", { name: "Создать диалог" }).click();
  await page.getByLabel("Сообщение", { exact: true }).fill("Проверить срок");
  await page.getByRole("button", { name: "Сохранить сообщение" }).click();
  await expect(page.getByRole("list", { name: "Сообщения" }).getByText("Проверить срок")).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: conversation.title }).click();
  await expect(page.getByRole("list", { name: "Сообщения" }).getByText("Проверить срок")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
});

test("opens project dialogues from the project and keeps them separate from general chat", async ({ page }) => {
  const projectId = "00000000-0000-4000-8000-000000000001";
  const root = "**/api/v1/workspaces/example";
  const url = root + "/ai/conversations";
  const project = root + "/projects/" + projectId;
  const conversation = { id: "sample", title: "Решения по запуску", project_id: projectId };
  await page.route(root, (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(project + "**", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(project, (route) => route.fulfill({ json: {
    id: projectId, name: "Запуск", description: "", project_owner: false,
  } }));
  await page.route(url, (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { items: [], next_cursor: null } });
    expect(route.request().postDataJSON()).toEqual({ title: conversation.title, project_id: projectId });
    return route.fulfill({ status: 201, json: conversation });
  });
  await page.route(url + "?project_id=" + projectId, (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(url + "/sample/messages", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));

  await page.goto(`/workspace/example#projects/${projectId}`);
  await page.getByRole("link", { name: "Диалоги проекта" }).press("Enter");
  await expect(page.getByRole("heading", { name: "Диалоги проекта" })).toBeVisible();
  await page.getByLabel("Название диалога").fill(conversation.title);
  await page.getByRole("button", { name: "Создать диалог" }).click();
  await expect(page.getByRole("heading", { name: conversation.title })).toBeVisible();
  await page.getByRole("link", { name: "Вернуться к проекту" }).click();
  await expect(page.getByRole("heading", { name: "Запуск" })).toBeVisible();
  await page.goto("/workspace/example#ai");
  await expect(page.getByText("Диалогов пока нет.")).toBeVisible();
  await expect(page.getByRole("button", { name: conversation.title })).toHaveCount(0);
});
