import { expect, test } from "@playwright/test";

const workspace = "/workspace/example";
const workspaceApi = "**/api/v1/workspaces/example";

test("keeps the workspace and navigation within the screen while the task list scrolls", async ({ page }) => {
  await page.route(workspaceApi, (route) => route.fulfill({ json: { name: "Проверка прокрутки", role: "owner" } }));
  await page.route("**/api/v1/workspaces/example/tasks/today?*", (route) => route.fulfill({
    json: { items: Array.from({ length: 32 }, (_, index) => ({
      id: String(index), workspace_id: "example", title: `Задача ${index + 1}`,
      description: Array.from({ length: 45 }, () => "Описание задачи.").join("\n"),
      priority: "normal", status: "open", tags: [], version: 1,
    })), next_cursor: null },
  }));
  for (const [width, height] of [[1280, 620], [844, 390], [390, 844], [320, 568]]) {
    await page.setViewportSize({ width, height });
    await page.goto(workspace);
    const list = page.getByRole("region", { name: "Список задач" });
    const header = page.getByRole("link", { name: "Проверка прокрутки" });
    await expect(list.getByRole("button", { name: "Задача 32", exact: true })).toBeVisible();
    const before = await header.boundingBox();
    await expect.poll(() => list.evaluate((node) => node.scrollHeight > node.clientHeight)).toBe(true);
    await list.evaluate((node) => { node.scrollTop = node.scrollHeight; });
    await expect.poll(() => list.evaluate((node) => node.scrollTop)).toBeGreaterThan(0);
    expect(await header.boundingBox()).toEqual(before);
    expect(await page.evaluate(() => ({
      width: document.documentElement.scrollWidth,
      height: document.documentElement.scrollHeight,
      top: window.scrollY,
    }))).toEqual({ width, height, top: 0 });
    const nav = page.getByRole("navigation", { name: width <= 760 || height <= 460 ? "Разделы на телефоне" : "Разделы", exact: true });
    await expect(nav.getByRole("link", { name: "Сегодня" })).toBeInViewport();

    await list.getByRole("button", { name: "Задача 32", exact: true }).click();
    const details = page.getByRole("complementary", { name: "Детали задачи" });
    await expect(details.getByRole("button", { name: "Закрыть детали задачи" })).toBeInViewport();
    expect(await details.getByText("Описание задачи.").evaluate((node) => {
      const scroller = node.parentElement!;
      scroller.scrollTop = scroller.scrollHeight;
      return scroller.scrollTop > 0;
    })).toBe(true);
    await expect(details.getByRole("button", { name: "Закрыть детали задачи" })).toBeInViewport();
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
  }
});

test("resizes both panes, collapses navigation and delays action tips", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route(workspaceApi, (route) => route.fulfill({ json: { name: "Проверка панелей", role: "owner" } }));
  await page.route("**/api/v1/workspaces/example/tasks/today?*", (route) => route.fulfill({
    json: { items: [{
      id: "task", workspace_id: "example", title: "Тестовая задача", description: "",
      priority: "normal", status: "open", tags: [], version: 1,
    }], next_cursor: null },
  }));
  await page.goto(workspace);
  const sidebar = page.getByRole("separator", { name: "Ширина навигации" });
  await expect(sidebar).toHaveAttribute("aria-valuenow", "216");
  const area = (await sidebar.boundingBox())!;
  await page.mouse.move(area.x + area.width / 2, area.y + 120);
  await page.mouse.down();
  await page.mouse.move(area.x + area.width / 2 + 40, area.y + 120);
  await page.mouse.up();
  await expect(sidebar).toHaveAttribute("aria-valuenow", "256");
  await page.getByRole("button", { name: "Свернуть навигацию" }).click();
  await expect(sidebar).toHaveCount(0);
  await page.getByRole("button", { name: "Показать навигацию" }).click();
  await expect(sidebar).toHaveAttribute("aria-valuenow", "256");
  await page.reload();
  await expect(sidebar).toHaveAttribute("aria-valuenow", "256");

  const task = page.getByRole("button", { name: "Тестовая задача" });
  await task.click();
  const details = page.getByRole("complementary", { name: "Детали задачи" });
  const divider = page.getByRole("separator", { name: "Ширина панели задачи" });
  await divider.press("ArrowLeft");
  await expect(divider).toHaveAttribute("aria-valuenow", "342");
  const action = details.getByRole("button", { name: "Изменить задачу" });
  await action.hover();
  const tooltip = details.getByText("Изменить задачу", { exact: true });
  await expect(tooltip).toBeHidden();
  await expect(tooltip).toBeVisible({ timeout: 5000 });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(divider).toBeHidden();
  await expect(details).toBeVisible();
  await details.getByRole("button", { name: "Закрыть детали задачи" }).click();
  await expect(task).toBeFocused();
});

test("navigates the workspace with keyboard and touch layouts and keeps display preferences", async ({ page }) => {
  await page.route(workspaceApi, (route) => route.fulfill({ json: { name: "Рабочее пространство теста", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route("**/api/v1/workspaces/example/tasks/today?*", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  let saved: { id: string; body: string } | undefined;
  const keys: string[] = [];
  await page.route("**/api/v1/workspaces/example/inbox", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { items: saved ? [saved] : [], next_cursor: null } });
    keys.push(route.request().headers()["idempotency-key"]);
    saved = { id: "synthetic", body: route.request().postDataJSON().body };
    if (keys.length === 1) return route.abort("connectionreset");
    return route.fulfill({ status: 201, json: saved });
  });
  await page.goto(workspace);
  const title = page.getByRole("heading", { level: 1 });
  await expect(title).toHaveText("Сегодня");
  for (const width of [320, 390, 768, 1024, 1440, 1920, 2560]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  await page.getByRole("button", { name: "Только открытые" }).click();
  await page.reload();
  await expect(page.getByRole("button", { name: "Только открытые" })).toHaveAttribute("aria-pressed", "false");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.keyboard.press("Control+k");
  await page.getByRole("searchbox").fill("Настройки");
  await page.getByRole("dialog").getByRole("link", { name: "Настройки" }).click();
  await expect(title).toHaveText("Настройки");
  await page.getByRole("button", { name: "Тёмная тема" }).click();
  await page.getByRole("checkbox", { name: "Показывать Финансы" }).uncheck();
  await page.getByRole("checkbox", { name: "В избранном Календарь" }).check();
  await page.reload();
  await expect(page.getByRole("button", { name: "Тёмная тема" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("checkbox", { name: "Показывать Финансы" })).not.toBeChecked();
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(page.getByRole("group", { name: "Избранное" }).getByRole("link", { name: "Календарь" })).toBeVisible();
  await page.getByRole("button", { name: "+ Добавить" }).click();
  await page.getByRole("textbox", { name: "Текст" }).fill("Синтетический черновик");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "+ Добавить" }).click();
  await expect(page.getByRole("textbox", { name: "Текст" })).toHaveValue("Синтетический черновик");
  await page.getByRole("button", { name: "Сохранить" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Текст" })).toHaveValue("Синтетический черновик");
  await page.getByRole("button", { name: "Сохранить" }).click();
  await expect(title).toHaveText("Входящие");
  await expect(page.getByRole("paragraph").filter({ hasText: "Синтетический черновик" })).toBeVisible();
  expect(keys).toEqual([keys[0], keys[0]]);
  expect(keys[0]).toBeTruthy();
});

test("shows access denial and keeps only the public fallback in the offline cache", async ({ page, context, request }) => {
  await page.route(workspaceApi, (route) => route.fulfill({ status: 404 }));
  await page.goto(workspace);
  await expect(page.getByText("Рабочее пространство недоступно.")).toBeVisible();
  const manifest = await request.get("/manifest.webmanifest");
  expect(manifest.ok()).toBe(true);
  const metadata = await manifest.json();
  expect(metadata.display).toBe("standalone");
  for (const name of ["/synapsex-192.png", "/synapsex-512.png", "/synapsex-favicon-light.png", "/synapsex-favicon-dark.png"]) {
    expect((await request.get(name)).ok()).toBe(true);
  }
  await page.evaluate(() => navigator.serviceWorker.ready.then(() => undefined));
  await page.waitForFunction(() => Boolean(navigator.serviceWorker.controller));
  const cdp = await context.newCDPSession(page);
  const { installabilityErrors } = await cdp.send("Page.getInstallabilityErrors");
  expect(installabilityErrors).toEqual([]);
  await cdp.detach();
  const cached = await page.evaluate(async () => {
    const cache = await caches.open("synapsex-offline-v1");
    return (await cache.keys()).map((entry) => new URL(entry.url).pathname);
  });
  expect(cached).toEqual(["/offline.html"]);
  await context.setOffline(true);
  await page.goto(workspace);
  await expect(page.getByRole("heading", { name: "Нет подключения" })).toBeVisible();
});
