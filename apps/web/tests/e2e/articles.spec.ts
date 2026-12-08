import { expect, test } from "@playwright/test";

test.use({ viewport: { width: 320, height: 720 }, hasTouch: true, colorScheme: "dark" });

test("creates a knowledge card, searches it and opens its version history", async ({ page }) => {
  const root = "**/api/v1/workspaces/example";
  const endpoint = root + "/knowledge";
  const card = { id: "sample", title: "Правило отклика", body: "Проверить срок", category: "proposal_rule",
    tags: ["отклик"], version: 1 };
  let created = false;
  await page.route(root, (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(endpoint + "?*", (route) => {
    const query = new URL(route.request().url()).searchParams.get("query");
    const items = created && (!query || query === "срок") ? [card] : [];
    return route.fulfill({ json: { items, next_cursor: null } });
  });
  await page.route(endpoint, (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { items: created ? [card] : [], next_cursor: null } });
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    expect(route.request().postDataJSON()).toEqual({
      title: card.title, body: card.body, category: card.category, tags: card.tags,
    });
    created = true;
    return route.fulfill({ status: 201, json: card });
  });
  await page.route(endpoint + "/sample", (route) => route.fulfill({ json: card }));
  await page.route(endpoint + "/sample/versions", (route) => route.fulfill({ json: { items: [card], next_cursor: null } }));
  await page.route(root + "/notes?*", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));

  await page.goto("/workspace/example#knowledge");
  await page.getByRole("button", { name: "Карточки", exact: true }).click();
  await page.getByRole("button", { name: "Новая карточка" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Название", { exact: true }).fill(card.title);
  await dialog.getByRole("combobox", { name: "Категория" }).selectOption(card.category);
  await dialog.getByLabel("Теги через запятую").fill(card.tags[0]);
  await dialog.getByLabel("Текст карточки").fill(card.body);
  await dialog.getByRole("button", { name: "Сохранить карточку" }).click();
  await expect(page.getByText("Карточка сохранена.")).toBeVisible();
  await page.getByRole("searchbox", { name: "Поиск" }).fill("срок");
  await page.getByRole("button", { name: "Найти", exact: true }).click();
  await page.getByRole("button", { name: card.title }).click();
  await dialog.getByRole("button", { name: "История версий" }).click();
  await dialog.getByText(`Версия 1 · ${card.title}`).click();
  await expect(dialog.getByText(card.body, { exact: true }).last()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
});
