import { expect, test } from "@playwright/test";

test("uploads a file and displays its quarantine status", async ({ page }) => {
  const root = "**/api/v1/workspaces/example";
  const file = { id: "sample", name: "plan.txt", size: 4, media_type: "text/plain", state: "quarantined" };
  let uploaded = false;
  let trashed = false;
  await page.route(root, (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route(root + "/notes?*", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(root + "/files", (route) => {
    if (route.request().method() === "GET") return route.fulfill({
      json: { items: uploaded && !trashed ? [file] : [], next_cursor: null },
    });
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    expect(route.request().headers()["x-csrf-token"]).toBe("synthetic");
    expect(route.request().headers()["x-file-name"]).toBe("plan.txt");
    expect(route.request().postData()).toBe("plan");
    uploaded = true;
    return route.fulfill({ status: 201, json: file });
  });
  await page.route(root + "/files?trash=true", (route) =>
    route.fulfill({ json: { items: trashed ? [file] : [], next_cursor: null } }));
  await page.route(root + "/files/sample/lifecycle", (route) => {
    const { action } = route.request().postDataJSON();
    expect(action).toBe(trashed ? "restore" : "trash");
    trashed = action === "trash";
    return route.fulfill({ json: file });
  });
  await page.route(root + "/files/sample/scan", (route) =>
    route.fulfill({ json: { ...file, state: "clean" } }));
  await page.route(root + "/files/sample/content", (route) =>
    route.fulfill({ body: "plan", contentType: "application/octet-stream" }));
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/workspace/example#knowledge");
  await page.getByRole("button", { name: "Файлы", exact: true }).click();
  await page.getByLabel("Файл", { exact: true }).setInputFiles({
    name: "plan.txt", mimeType: "text/plain", buffer: Buffer.from("plan"),
  });
  await page.getByRole("button", { name: "Загрузить в карантин" }).click();
  await expect(page.getByText("Файл помещён в карантин.")).toBeVisible();
  await expect(page.getByText("plan.txt", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Скачать" })).toHaveCount(0);
  await page.getByRole("button", { name: "Проверить «plan.txt»" }).click();
  await expect(page.getByRole("link", { name: "Скачать" })).toBeVisible();
  await page.getByRole("button", { name: "Предпросмотр", exact: true }).click();
  await expect(page.getByText("plan", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "В корзину «plan.txt»" }).click();
  await expect(page.getByText("Файл в корзине.")).toBeVisible();
  await page.getByRole("button", { name: "Корзина файлов" }).click();
  await page.getByRole("button", { name: "Восстановить «plan.txt»" }).click();
  await expect(page.getByText("Файл восстановлен.")).toBeVisible();
  await expect(page.getByText("Корзина пуста.")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
});
