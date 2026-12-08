import { expect, test } from "@playwright/test";

test.use({ viewport: { width: 320, height: 720 }, hasTouch: true, colorScheme: "dark" });

test("retries project creation and navigates between a project and its source order", async ({ page }) => {
  const projectId = "00000000-0000-4000-8000-000000000001";
  const orderId = "00000000-0000-4000-8000-000000000002";
  const orderProjectId = "00000000-0000-4000-8000-000000000003";
  const scope = "**/api/v1/workspaces/example";
  const routes = scope + "/projects";
  const created_at = "2026-12-08T05:00:00Z";
  const personal = { id: projectId, name: "Личный план", description: "Черновик", order_id: null, created_at };
  const converted = { ...personal, id: orderProjectId, name: "Проект из заказа", order_id: orderId };
  let firstKey: string | undefined;

  await page.route(scope, (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(routes, (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { items: [], next_cursor: null } });
    const key = route.request().headers()["idempotency-key"];
    expect(key).toBeTruthy();
    expect(route.request().postDataJSON()).toEqual({ name: personal.name, description: personal.description });
    if (!firstKey) {
      firstKey = key;
      return route.fulfill({ status: 503 });
    }
    expect(key).toBe(firstKey);
    return route.fulfill({ status: 201, json: personal });
  });
  await page.route(routes + "/" + projectId, (route) => route.fulfill({ json: personal }));
  await page.route(routes + "/" + orderProjectId, (route) => route.fulfill({ json: converted }));
  await page.route(routes + "/from-order/" + orderId, (route) => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().headers()["x-csrf-token"]).toBe("synthetic");
    return route.fulfill({ json: converted });
  });
  await page.route(scope + "/orders?*", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(scope + "/orders/" + orderId, (route) => route.fulfill({ json: {
    id: orderId, title: converted.name, platform: "Kwork", currency: "RUB", status: "new", version: 1,
  } }));

  await page.goto("/workspace/example#projects");
  await expect(page.getByText("Проектов пока нет.")).toBeVisible();
  await page.getByRole("button", { name: "Новый проект" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Название").fill(personal.name);
  await dialog.getByLabel("Описание").fill(personal.description);
  const submit = dialog.getByRole("button", { name: "Создать проект" });
  await submit.click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(dialog.getByLabel("Название")).toHaveValue(personal.name);
  await submit.click();
  await expect(page.getByRole("heading", { name: personal.name })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);

  await page.goto(`/workspace/example#clients/${orderId}`);
  await dialog.getByRole("button", { name: "Создать проект из сохранённого заказа" }).click();
  await dialog.getByRole("link", { name: "Открыть связанный проект" }).click();
  await expect(page.getByRole("heading", { name: converted.name })).toBeVisible();
  await page.getByRole("link", { name: "Открыть исходный заказ" }).click();
  await expect(dialog.getByLabel("Название")).toHaveValue(converted.name);
});
