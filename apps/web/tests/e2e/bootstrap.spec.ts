import { expect, test } from "@playwright/test";

test("opens the web entry and reaches FastAPI through the same origin", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto("/");

  await expect(page.getByRole("heading", { level: 1 })).toContainText("Планируйте день.");
  await expect(page.locator('img[src="/planning-hero.webp"]')).toHaveJSProperty("naturalWidth", 1280);
  await expect(page.getByRole("link", { name: "Войти", exact: true })).toHaveAttribute("href", "/login");
  await expect(page.locator("html")).toHaveAttribute("lang", "ru");
  for (const width of [320, 2560]) {
    await page.setViewportSize({ width, height: 768 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      width,
    );
  }
  const firstScreen = await page.getByRole("navigation").locator("../..").boundingBox();
  expect(firstScreen).toMatchObject({ x: 0, y: 0, width: 2560 });
  const features = await page.locator("#features").boundingBox();
  expect(features?.y).toBeGreaterThanOrEqual(768);
  await expect(page.locator('img[src="/planning-hero.webp"]')).toBeInViewport({ ratio: 1 });

  const health = await page.evaluate(async () => {
    const response = await fetch("/api/v1/health");
    return { status: response.status, body: await response.json() };
  });

  expect(health).toEqual({ status: 200, body: { status: "ok" } });
});
