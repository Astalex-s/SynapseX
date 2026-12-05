import { expect, test } from "@playwright/test";
import type { components } from "@synapsex/api-client";

test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

test("creates an order, changes its status and finds it with filters", async ({ page }) => {
  const url = "**/api/v1/workspaces/example/orders";
  const timestamp = "2026-12-05T05:00:00Z";
  let order: components["schemas"]["Order"] | undefined;
  await page.route("**/api/v1/workspaces/example", (route) =>
    route.fulfill({ json: { name: "Планирование", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(url, (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { items: order ? [order] : [], next_cursor: null } });
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    const draft: components["schemas"]["OrderInput"] = route.request().postDataJSON();
    expect(draft.quoted_amount).toBe("1200.35");
    order = { ...draft, id: "sample", version: 1, created_at: timestamp, updated_at: timestamp };
    return route.fulfill({ status: 201, json: order });
  });
  await page.route(url + "?*", (route) => {
    const params = new URL(route.request().url()).searchParams;
    const visible = order && (!params.has("status") || params.get("status") === order.status);
    return route.fulfill({ json: { items: visible ? [order] : [], next_cursor: null } });
  });
  await page.route(url + "/sample", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: order });
    if (!order) throw new Error("Missing order fixture");
    expect(route.request().headers()["if-match"]).toBe(`"${order.version}"`);
    const draft: components["schemas"]["OrderInput"] = route.request().postDataJSON();
    expect(draft.status).toBe("in_progress");
    if (order.version === 1) {
      order = { ...order, comment: "Обновление из другой вкладки", version: 2 };
      return route.fulfill({ status: 409 });
    }
    expect(draft.comment).toBe("Обновление из другой вкладки");
    order = { ...order, ...draft, version: 3 };
    return route.fulfill({ json: order });
  });
  await page.route(url + "/sample/history", (route) => route.fulfill({ json: {
    items: [{ previous_status: "new", status: "in_progress", changed_at: timestamp, version: 3 }],
    next_cursor: null,
  } }));

  await page.goto("/workspace/example#clients");
  await page.getByRole("button", { name: "Новый заказ" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Название").fill("Лендинг для студии");
  await dialog.getByLabel("Площадка").fill("Kwork");
  await dialog.getByLabel("Стоимость").fill("1200,35");
  await dialog.getByRole("button", { name: "Сохранить заказ" }).click();
  await expect(dialog).toBeHidden();
  const button = page.getByRole("button", { name: "Лендинг для студии" });
  await button.click();
  await dialog.getByLabel("Статус").selectOption("in_progress");
  await dialog.getByRole("button", { name: "Сохранить заказ" }).click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await dialog.getByRole("button", { name: "Загрузить текущую версию" }).click();
  await expect(dialog.getByLabel("Статус")).toHaveValue("in_progress");
  await expect(dialog.getByLabel("Комментарий")).toHaveValue("Обновление из другой вкладки");
  await dialog.getByRole("button", { name: "Сохранить заказ" }).click();
  await expect(dialog).toBeHidden();
  await page.getByLabel("Статус").selectOption("new");
  await page.getByRole("button", { name: "Найти" }).click();
  await expect(page.getByText("Заказы не найдены.")).toBeVisible();
  await page.getByLabel("Статус").selectOption("in_progress");
  await page.getByRole("button", { name: "Найти" }).click();
  await button.click();
  await dialog.getByRole("button", { name: "Показать историю" }).click();
  await expect(dialog.getByText("Новый → В работе")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await dialog.getByRole("button", { name: "Закрыть заказ" }).click();
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(page.getByRole("table", { name: "Заказы" })).toBeVisible();
  await page.getByRole("button", { name: "Компактный список" }).click();
  await expect(page.getByRole("list", { name: "Список заказов" })).toBeVisible();
});
