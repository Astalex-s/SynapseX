import { expect, test } from "@playwright/test";

test.use({ viewport: { width: 320, height: 720 }, hasTouch: true, colorScheme: "dark" });

test("saves formatted notes and renders pasted HTML as literal text", async ({ page }) => {
  const root = "**/api/v1/workspaces/example";
  const title = "Личный план";
  const body = "**Срок** _важно_ <img src=x onerror=alert(1)>";
  let note: { title: string; body: string; status: string; priority: string; pinned: boolean; due_date: string } | undefined;
  await page.route(root, (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(root + "/notes?*", (route) => route.fulfill({ json: { items: note ? [{ ...note, id: "sample" }] : [], next_cursor: null } }));
  await page.route(root + "/notes", (route) => {
    expect(route.request().headers()["idempotency-key"]).toBeTruthy();
    note = route.request().postDataJSON();
    expect(note).toMatchObject({ title, body, pinned: true, due_date: "2026-12-10" });
    return route.fulfill({ status: 201, json: { ...note, id: "sample", version: 1 } });
  });
  await page.route(root + "/notes/sample", (route) => route.fulfill({ json: { ...note, id: "sample", version: 1 } }));
  await page.goto("/workspace/example#knowledge");
  await page.getByRole("button", { name: "Новая заметка" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Название").fill(title);
  await dialog.getByLabel("Текст заметки").fill(body);
  await dialog.getByLabel("Срок", { exact: true }).fill("2026-12-10");
  await dialog.getByLabel("Закрепить").check();
  await dialog.getByRole("button", { name: "Предпросмотр" }).click();
  await expect(dialog.locator("strong")).toHaveText("Срок");
  await expect(dialog.locator("em")).toHaveText("важно");
  await expect(dialog.getByText("<img src=x onerror=alert(1)>", { exact: false })).toBeVisible();
  await expect(dialog.locator("img")).toHaveCount(0);
  await dialog.getByRole("button", { name: "Сохранить заметку" }).click();
  await expect(page.getByText("Заметка сохранена.")).toBeVisible();
  await page.getByRole("button", { name: title }).click();
  await expect(dialog.getByLabel("Текст заметки")).toHaveValue(body);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await page.setViewportSize({ width: 2560, height: 1000 });
  await expect(dialog.getByLabel("Текст заметки")).toBeVisible();
});
