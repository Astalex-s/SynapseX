import { expect, test } from "@playwright/test";

test.use({ viewport: { width: 320, height: 720 }, hasTouch: true, colorScheme: "dark" });

test("completes a project and opens its private case draft", async ({ page }) => {
  const root = "**/api/v1/workspaces/example";
  const id = "00000000-0000-4000-8000-000000000001";
  const url = `${root}/projects/${id}`;
  const project = { id, name: "План запуска", version: 1, description: "Закрытые детали" };
  await page.route(root, (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(url, (route) => route.fulfill({ json: project }));
  await page.route(url + "/upcoming-tasks?*", (route) => route.fulfill({ json: [] }));
  await page.route(url + "/milestones", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(url + "/completion", (route) => {
    expect(route.request().headers()["if-match"]).toBe('"1"');
    expect(route.request().postDataJSON()).toEqual({ completed: true });
    return route.fulfill({ json: { ...project, completed_at: "2026-12-09T12:00:00Z", version: 2 } });
  });
  await page.route(url + "/portfolio-draft", (route) => {
    if (route.request().method() === "PATCH") {
      expect(route.request().headers()["if-match"]).toBe('"1"');
      return route.fulfill({ json: 2 });
    }
    return route.fulfill({ json: { title: project.name, body: "", version: 1 } });
  });
  await page.route(url + "/portfolio-publication", (route) => {
    expect(route.request().headers()["if-match"]).toBe('"2"');
    expect(route.request().postDataJSON()).toEqual({ reviewed: true });
    return route.fulfill({ json: { id } });
  });
  await page.goto(`/workspace/example#projects/${id}`);
  await expect(page.getByRole("button", { name: "Открыть черновик кейса" })).toHaveCount(0);
  await page.getByRole("button", { name: "Завершить проект" }).click();
  await page.getByRole("button", { name: "Открыть черновик кейса" }).click();
  const draft = page.getByRole("region", { name: "Черновик кейса" });
  await expect(draft.getByRole("heading", { name: project.name })).toBeVisible();
  await expect(draft.getByText(project.description)).toHaveCount(0);
  const publish = draft.getByRole("button", { name: "Опубликовать кейс" });
  await expect(publish).toBeDisabled();
  await draft.getByRole("textbox", { name: "Текст кейса" }).fill("Публичное описание");
  await draft.getByRole("button", { name: "Сохранить черновик" }).click();
  await draft.getByRole("checkbox").check();
  await publish.click();
  await expect(draft.getByRole("link", { name: "Публичная ссылка" })).toHaveAttribute("href", `/portfolio/${id}`);
  await page.route(`**/api/v1/portfolio/${id}`, (route) =>
    route.fulfill({ json: { title: "Публичный кейс", body: "<script>Обычный текст</script>" } }));
  await page.goto(`/portfolio/${id}`);
  await expect(page.getByRole("heading", { name: "Публичный кейс" })).toBeVisible();
  await expect(page.getByText("<script>Обычный текст</script>", { exact: true })).toBeVisible();
});

test("the owner confirms project access with a password and a viewer has no management controls", async ({ page }) => {
  const root = "**/api/v1/workspaces/example";
  const id = "00000000-0000-4000-8000-000000000001";
  const endpoint = `${root}/projects/${id}`;
  let owner = true;
  await page.route(root, (route) => route.fulfill({ json: { name: "Пространство", role: "member" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(endpoint, (route) => route.fulfill({ json: { id, name: "Проект", project_owner: owner } }));
  await page.route(endpoint + "/upcoming-tasks?*", (route) => route.fulfill({ json: [] }));
  await page.route(endpoint + "/milestones", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(endpoint + "/access", (route) => {
    expect(route.request().method()).toBe("PUT");
    expect(route.request().postDataJSON()).toEqual({
      email: "member@example.test", password: "synthetic", grant: true,
    });
    return route.fulfill({ body: "null", contentType: "application/json" });
  });
  await page.goto(`/workspace/example#projects/${id}`);
  await page.getByText("Управление доступом").click();
  await page.getByLabel("Email участника рабочего пространства").fill("member@example.test");
  await page.getByLabel("Ваш текущий пароль").fill("synthetic");
  await page.getByRole("button", { name: "Подтвердить" }).click();
  await expect(page.getByText("Доступ на просмотр выдан.")).toBeVisible();
  await expect(page.getByLabel("Ваш текущий пароль")).toHaveValue("");
  owner = false;
  await page.reload();
  await expect(page.getByRole("heading", { name: "Проект", exact: true })).toBeVisible();
  await expect(page.getByText("Управление доступом")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Архивировать проект" })).toHaveCount(0);
});

test("moves a project to the archive and restores it", async ({ page }) => {
  const root = "**/api/v1/workspaces/example";
  const id = "00000000-0000-4000-8000-000000000001";
  const url = `${root}/projects/${id}`;
  let project = { id, name: "План запуска", version: 1, archived_at: null as string | null };
  await page.route(root, (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(url, (route) => route.fulfill({ json: project }));
  await page.route(url + "/upcoming-tasks?*", (route) => route.fulfill({ json: [] }));
  await page.route(url + "/milestones", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(/\/projects(?:\?archived=true)?$/, (route) => {
    const archived = new URL(route.request().url()).searchParams.has("archived");
    return route.fulfill({ json: { items: archived === Boolean(project.archived_at) ? [project] : [], next_cursor: null } });
  });
  await page.route(url + "/archive", (route) => {
    expect(route.request().headers()["if-match"]).toBe(`"${project.version}"`);
    const { archived } = route.request().postDataJSON();
    project = { ...project, version: project.version + 1, archived_at: archived ? "2026-12-08T05:00:00Z" : null };
    return route.fulfill({ json: project });
  });
  await page.goto(`/workspace/example#projects/${id}`);
  await page.getByRole("button", { name: "Архивировать проект" }).click();
  await expect(page.getByText("Проект в архиве.")).toBeVisible();
  await page.getByRole("link", { name: "Все проекты" }).click();
  await expect(page.getByText("Проектов пока нет.")).toBeVisible();
  await page.getByRole("button", { name: "Архив проектов" }).click();
  await page.getByRole("link", { name: project.name }).click();
  await page.getByRole("button", { name: "Восстановить проект" }).click();
  await expect(page.getByRole("button", { name: "Архивировать проект" })).toBeVisible();
});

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
  await page.route(routes + "/*/upcoming-tasks?*", (route) => route.fulfill({ json: [] }));
  await page.route(routes + "/*/milestones", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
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

test("updates a task's project and shows it among upcoming project tasks", async ({ page }) => {
  const projectId = "00000000-0000-4000-8000-000000000001";
  const scope = "**/api/v1/workspaces/example";
  const project = { id: projectId, name: "Подготовка проекта", order_id: null, created_at: "2026-12-08T05:00:00Z", description: "" };
  const original = {
    id: "task", workspace_id: "example", title: "Согласовать план",
    priority: "normal", description: "", estimate_seconds: null, status: "open",
    start_date: "2026-12-08", due_date: null, tags: [], version: 1,
  };
  let task = { ...original };
  let linked = false;
  await page.route(scope, (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(scope + "/tasks?*", (route) => route.fulfill({ json: { items: [task], next_cursor: null } }));
  await page.route(scope + "/tasks/options", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(scope + "/tasks/task/project", (route) => route.fulfill({
    json: linked ? { id: projectId, name: project.name } : null,
  }));
  await page.route(scope + "/projects", (route) => route.fulfill({ json: { items: [project], next_cursor: null } }));
  await page.route(scope + "/projects/" + projectId, (route) => route.fulfill({ json: project }));
  await page.route(scope + "/projects/" + projectId + "/milestones",
    (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(scope + "/projects/" + projectId + "/upcoming-tasks?*", (route) => route.fulfill({
    json: linked ? [{ id: task.id, title: task.title, day: task.start_date }] : [],
  }));
  await page.route(scope + "/tasks/task/details", (route) => {
    expect(route.request().headers()["if-match"]).toBe(`"${task.version}"`);
    const body = route.request().postDataJSON();
    expect(body.project_id).toBe(linked ? null : projectId);
    linked = body.project_id === projectId;
    task = { ...task, version: task.version + 1 };
    return route.fulfill({ json: task });
  });

  await page.goto("/workspace/example#tasks");
  const inspector = page.getByRole("complementary", { name: "Детали задачи" });
  await page.getByRole("button", { name: task.title }).click();
  await inspector.getByRole("button", { name: "Изменить задачу" }).click();
  const projectField = inspector.getByRole("combobox", { name: "Проект", exact: true });
  await projectField.selectOption(projectId);
  await inspector.getByRole("button", { name: "Сохранить задачу" }).click();
  await expect(projectField).toBeHidden();

  await page.goto(`/workspace/example#projects/${projectId}`);
  const upcoming = page.getByRole("region", { name: "Ближайшие задачи" });
  await expect(upcoming.getByText(task.title)).toBeVisible();
  await expect(upcoming.locator("time")).toHaveAttribute("datetime", task.start_date);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await page.setViewportSize({ width: 2560, height: 1000 });
  await expect(upcoming.getByText(task.title)).toBeVisible();

  await page.goto("/workspace/example#tasks");
  await page.getByRole("button", { name: task.title }).click();
  await inspector.getByRole("button", { name: "Изменить задачу" }).click();
  await expect(projectField).toHaveValue(projectId);
  await projectField.selectOption("");
  await inspector.getByRole("button", { name: "Сохранить задачу" }).click();
  await expect(projectField).toBeHidden();
  await page.goto(`/workspace/example#projects/${projectId}`);
  await expect(upcoming.getByText("Нет открытых задач с датой на сегодня или позже.")).toBeVisible();
});

test("adds and completes a milestone with retry and stale-version recovery", async ({ page }) => {
  const projectId = "00000000-0000-4000-8000-000000000001";
  const milestoneId = "00000000-0000-4000-8000-000000000002";
  const projectApi = `**/api/v1/workspaces/example/projects/${projectId}`;
  const title = "Согласование макета";
  const due = "2026-12-18";
  const now = "2026-12-08T05:00:00Z";
  let key: string | undefined;
  let milestone: { id: string; title: string; due_date: string; completed_at: string | null; version: number } | undefined;
  await page.route("**/api/v1/workspaces/example", (route) => route.fulfill({ json: { name: "Пространство", role: "owner" } }));
  await page.route("**/api/v1/session", (route) => route.fulfill({ json: { csrf_token: "synthetic" } }));
  await page.route(projectApi, (route) => route.fulfill({ json: {
    id: projectId, name: "Запуск", description: "", order_id: null, created_at: now,
  } }));
  await page.route(projectApi + "/upcoming-tasks?*", (route) => route.fulfill({ json: [] }));
  await page.route(projectApi + "/milestones", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { items: milestone ? [milestone] : [], next_cursor: null } });
    const sentKey = route.request().headers()["idempotency-key"];
    expect(sentKey).toBeTruthy();
    expect(route.request().postDataJSON()).toEqual({ title, due_date: due });
    if (!key) {
      key = sentKey;
      return route.fulfill({ status: 503 });
    }
    expect(sentKey).toBe(key);
    milestone = { id: milestoneId, title, due_date: due, completed_at: null, version: 1 };
    return route.fulfill({ status: 201, json: milestone });
  });
  await page.route(projectApi + "/milestones/" + milestoneId, (route) => {
    if (!milestone) throw new Error("Missing milestone fixture");
    const version = route.request().headers()["if-match"];
    if (milestone.version === 1) {
      expect(version).toBe('"1"');
      milestone = { ...milestone, version: 2 };
      return route.fulfill({ status: 409 });
    }
    expect(version).toBe(`"${milestone.version}"`);
    const { completed } = route.request().postDataJSON();
    milestone = { ...milestone, version: milestone.version + 1, completed_at: completed ? now : null };
    return route.fulfill({ json: milestone });
  });

  await page.goto(`/workspace/example#projects/${projectId}`);
  const region = page.getByRole("region", { name: "Этапы проекта" });
  await expect(region.getByText("Этапов пока нет.")).toBeVisible();
  await region.getByRole("button", { name: "Добавить этап" }).press("Enter");
  await region.getByLabel("Название этапа").fill(title);
  await region.getByLabel("Срок этапа").fill(due);
  const save = region.getByRole("button", { name: "Сохранить этап" });
  await save.click();
  await expect(region.getByRole("alert")).toBeVisible();
  await expect(region.getByLabel("Название этапа")).toHaveValue(title);
  await save.click();
  await expect(region.getByText("Этап добавлен.")).toBeVisible();
  const finish = region.getByRole("button", { name: `Завершить этап «${title}»` });
  await finish.click();
  await expect(region.getByRole("alert")).toBeVisible();
  await region.getByRole("button", { name: "Обновить этапы" }).click();
  await finish.click();
  await expect(region.getByText("Завершён", { exact: true })).toBeVisible();
  await expect(region.locator("time")).toHaveAttribute("datetime", due);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await page.setViewportSize({ width: 2560, height: 1000 });
  await region.getByRole("button", { name: `Вернуть в работу «${title}»` }).click();
  await expect(region.getByText("В работе", { exact: true })).toBeVisible();
});
