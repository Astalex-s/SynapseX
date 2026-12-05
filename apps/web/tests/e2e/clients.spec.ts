import { expect, test } from "@playwright/test";
import type { components } from "@synapsex/api-client";

test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

test("records a lead conversation and keeps it when the lead becomes a client", async ({ page }) => {
  const url = "**/api/v1/workspaces/example/clients";
  let card: components["schemas"]["Client"] | undefined;
  const notes: components["schemas"]["ClientNote"][] = [];
  await page.route("**/api/v1/workspaces/example", (route) =>
    route.fulfill({ json: { name: "Планирование", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route("**/api/v1/workspaces/example/orders?*", (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(url + "?*", (route) => {
    const kind = new URL(route.request().url()).searchParams.get("kind");
    return route.fulfill({ json: { items: card?.kind === kind ? [card] : [], next_cursor: null } });
  });
  await page.route(url, (route) => {
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    card = { ...route.request().postDataJSON(), id: "card", version: 1 };
    return route.fulfill({ status: 201, json: card });
  });
  await page.route(url + "/card", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: card });
    expect(route.request().headers()["if-match"]).toBe('"1"');
    expect(route.request().postDataJSON().kind).toBe("client");
    card = { ...route.request().postDataJSON(), id: "card", version: 2 };
    return route.fulfill({ json: card });
  });
  await page.route(url + "/card/notes", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { items: notes, next_cursor: null } });
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    notes.push({ ...route.request().postDataJSON(), id: "chat", created_at: "2026-12-05T05:00:00Z" });
    return route.fulfill({ status: 201, json: notes[0] });
  });
  await page.goto("/workspace/example#clients");
  await page.getByRole("button", { name: "Лиды", exact: true }).click();
  await page.getByRole("button", { name: "Новый лид" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Имя").fill("Анна");
  await dialog.getByLabel("Компания").fill("Студия");
  await dialog.getByLabel("Контакты").fill("fixture@example.test");
  await dialog.getByLabel("Шаблон сообщения").fill("Добрый день!");
  await dialog.getByRole("button", { name: "Сохранить карточку" }).click();
  await expect(dialog).toBeHidden();
  await page.getByRole("button", { name: "Анна", exact: true }).click();
  await dialog.getByLabel("Запись об общении").fill("Обсудили сроки");
  await dialog.getByRole("button", { name: "Добавить запись" }).click();
  await expect(dialog.getByText("Обсудили сроки")).toBeVisible();
  await dialog.getByLabel("Тип").selectOption("client");
  await dialog.getByRole("button", { name: "Сохранить карточку" }).click();
  await expect(dialog).toBeHidden();
  await page.getByRole("button", { name: "Клиенты", exact: true }).click();
  await page.getByRole("button", { name: "Анна", exact: true }).click();
  await dialog.getByRole("button", { name: "Показать записи" }).click();
  await expect(dialog.getByText("Обсудили сроки")).toBeVisible();
  await expect(dialog.getByLabel("Шаблон сообщения")).toHaveValue("Добрый день!");
});
