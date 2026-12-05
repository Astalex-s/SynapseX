import { expect, test } from "@playwright/test";

test("shows spreadsheet errors before allowing a confirmed import", async ({ page }) => {
  const url = "**/api/v1/workspaces/example/orders";
  const mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  const fingerprint = "a".repeat(64);
  let valid = false;
  let imported = false;
  await page.route("**/api/v1/workspaces/example", (route) =>
    route.fulfill({ json: { name: "Планирование", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(url + "?*", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(url + "/import/preview", (route) => {
    expect(route.request().headers()["content-type"]).toBe(mime);
    expect(route.request().headers()["x-csrf-token"]).toBe("synthetic");
    return route.fulfill({ json: {
      fingerprint, valid_count: valid ? 1 : 0,
      rows: [{ row: 2, title: valid ? "Новый заказ" : null, platform: "Kwork",
        errors: valid ? [] : ["Проверьте поля: title"] }],
    } });
  });
  await page.route(url + "/import?*", (route) => {
    expect(new URL(route.request().url()).searchParams.get("fingerprint")).toBe(fingerprint);
    imported = true;
    return route.fulfill({ json: { created: 1, skipped: 0 } });
  });
  await page.route(url + "/export?*", (route) => route.fulfill({
    contentType: mime, body: Buffer.from("synthetic spreadsheet fixture"),
  }));
  await page.goto("/workspace/example#clients");
  await page.getByRole("button", { name: "Excel", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Заказы в Excel" });
  const file = dialog.getByLabel("Файл Excel");
  await file.setInputFiles({ name: "invalid.xlsx", mimeType: mime, buffer: Buffer.from("invalid fixture") });
  await dialog.getByRole("button", { name: "Проверить файл" }).click();
  await expect(dialog.getByText("Проверьте поля: title")).toBeVisible();
  const confirm = dialog.getByRole("button", { name: "Импортировать заказы" });
  await expect(confirm).toBeDisabled();
  expect(imported).toBe(false);
  valid = true;
  await file.setInputFiles({ name: "valid.xlsx", mimeType: mime, buffer: Buffer.from("valid fixture") });
  await dialog.getByRole("button", { name: "Проверить файл" }).click();
  await expect(dialog.getByText("Строка 2 · Новый заказ")).toBeVisible();
  await confirm.click();
  await expect(dialog.getByText("Добавлено 1. Уже были импортированы 0.")).toBeVisible();
  const [download] = await Promise.all([
    page.waitForEvent("download"), dialog.getByRole("button", { name: "Скачать шаблон" }).click(),
  ]);
  expect(download.suggestedFilename()).toBe("synapsex-orders-template.xlsx");
});
