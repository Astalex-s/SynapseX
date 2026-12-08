import { expect, test } from "@playwright/test";

test("finds both kinds of material and opens the matching note", async ({ page }) => {
  const root = "**/api/v1/workspaces/example";
  await page.route(root, (route) => route.fulfill({ json: { name: "Пространство", role: "viewer" } }));
  await page.route(root + "/notes?*", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(root + "/search?*", (route) => {
    const query = new URL(route.request().url()).searchParams;
    expect(query.get("query")).toBe("план");
    const items = query.has("after_id")
      ? [{ id: "card", kind: "article", title: "Карточка плана" }]
      : [{ id: "note", kind: "note", title: "Заметка о плане" }];
    return route.fulfill({ json: { items, next_cursor: query.has("after_id") ? null : { id: "note", kind: "note" } } });
  });
  await page.route(root + "/notes/note", (route) => route.fulfill({ json: {
    id: "note", title: "Заметка о плане", body: "Текст заметки", status: "archived",
    priority: "normal", pinned: false, due_date: null, version: 1,
  } }));
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto("/workspace/example#knowledge");
  await page.getByRole("button", { name: "Поиск по материалам" }).click();
  await page.getByRole("searchbox", { name: "Поиск по заметкам и карточкам" }).fill("план");
  await page.getByRole("button", { name: "Найти материалы" }).click();
  await page.getByRole("button", { name: "Ещё результаты" }).click();
  await expect(page.getByRole("button", { name: "Карточка плана" })).toBeVisible();
  await page.getByRole("button", { name: "Заметка о плане" }).click();
  await expect(page.getByRole("dialog").getByText("Текст заметки")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
});
