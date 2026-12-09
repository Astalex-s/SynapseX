import { expect, test } from "@playwright/test";

test("attaches, downloads and unlinks a verified file from a note", async ({ page }) => {
  const root = "**/api/v1/workspaces/example";
  const file = { id: "sample", name: "plan.txt", state: "clean" };
  const note = { id: "note", title: "Заметка о плане", body: "Текст", priority: "normal", status: "active", version: 1 };
  const url = root + "/files/links/note/note";
  let attached = false;
  await page.route(root, (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(root + "/notes?*", (route) => route.fulfill({ json: { items: [note], next_cursor: null } }));
  await page.route(root + "/notes/note", (route) => route.fulfill({ json: note }));
  await page.route(url + "?*", (route) => route.fulfill({ json: { items: attached ? [file] : [], next_cursor: null } }));
  await page.route(url, (route) => route.fulfill({ json: { items: attached ? [file] : [], next_cursor: null } }));
  await page.route(root + "/files?attachable=true", (route) => route.fulfill({ json: { items: [file], next_cursor: null } }));
  await page.route(url + "/sample", (route) => {
    expect(route.request().method()).toBe("PUT");
    attached = route.request().postDataJSON().linked;
    return route.fulfill({ json: null });
  });
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/workspace/example#knowledge");
  await page.getByRole("button", { name: note.title }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText("Вложения", { exact: true }).click();
  await dialog.getByRole("button", { name: "Выбрать проверенный файл" }).click();
  await dialog.getByRole("combobox", { name: "Проверенный файл" }).selectOption(file.id);
  await dialog.getByRole("button", { name: "Прикрепить" }).click();
  await expect(dialog.getByRole("link", { name: file.name })).toHaveAttribute("download", file.name);
  await dialog.getByRole("button", { name: "Отвязать «plan.txt»" }).click();
  await expect(dialog.getByText("Вложений пока нет.")).toBeVisible();
});
