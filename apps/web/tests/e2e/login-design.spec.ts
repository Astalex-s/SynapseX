import { expect, test } from "@playwright/test";

test("keeps the branded login usable in both themes and preserves the form on failure", async ({ page }) => {
  await page.route("**/api/v1/session", (route) => route.fulfill({ status: 401 }));
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Вход в SynapseX" })).toBeVisible();
  await expect(page.locator('img[src="/synapsex-mark-large.webp"]')).toHaveJSProperty("naturalWidth", 480);

  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await expect(page.getByLabel("Почта")).toBeVisible();
    }
  }
  await page.getByLabel("Почта").fill("synthetic@example.test");
  await page.getByLabel("Пароль").fill("synthetic-test-password");
  await page.getByRole("button", { name: "Показать" }).click();
  await expect(page.getByLabel("Пароль")).toHaveAttribute("type", "text");
  await page.getByRole("button", { name: "Скрыть" }).click();
  await expect(page.getByLabel("Пароль")).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page.getByText("Проверьте почту и пароль.")).toBeVisible();
  await expect(page.getByLabel("Почта")).toHaveValue("synthetic@example.test");
  await expect(page.getByLabel("Пароль")).toHaveValue("synthetic-test-password");
});
