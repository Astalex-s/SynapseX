import { expect, test } from "@playwright/test";

test("signs in, opens a workspace, and revokes the browser session", async ({ page }) => {
  const email = process.env.SYNAPSEX_E2E_IDENTITY_EMAIL;
  const password = process.env.SYNAPSEX_E2E_IDENTITY_PASSWORD;
  const workspace = process.env.SYNAPSEX_E2E_IDENTITY_WORKSPACE;
  if (!email || !password || !workspace) {
    test.skip(true, "Requires a configured synthetic identity test account.");
    return;
  }

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("link", { name: "Войти", exact: true }).click();
  await page.getByLabel("Почта").fill(email);
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page.getByRole("button", { name: workspace, exact: true }).click();
  await expect(page.getByRole("heading", { name: workspace })).toBeVisible();
  await page.getByRole("link", { name: "Открыть рабочее пространство" }).click();
  await expect(page.getByRole("heading", { name: "Сегодня" })).toBeVisible();
  await page.getByRole("link", { name: workspace, exact: true }).click();
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Вход в SynapseX" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Войти", exact: true })).toBeEnabled();
});
