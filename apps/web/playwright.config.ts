import { defineConfig } from "@playwright/test";

const webUrl = "http://127.0.0.1:3100";

export default defineConfig({
  testDir: "./tests/e2e",
  use: {
    baseURL: webUrl,
    channel: process.env.PLAYWRIGHT_CHROMIUM_CHANNEL,
  },
  webServer: [
    {
      command: "npm run start",
      url: webUrl + "/health",
      env: { HOSTNAME: "127.0.0.1", PORT: "3100" },
    },
    {
      command: "uv run --locked uvicorn synapsex.bootstrap.app:app --host 127.0.0.1 --port 8000",
      cwd: "../api",
      url: "http://127.0.0.1:8000/api/v1/health",
    },
  ],
});
