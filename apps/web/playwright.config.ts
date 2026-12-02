import { defineConfig } from "@playwright/test";

const webUrl = "http://127.0.0.1:3100";
const apiPort = 8100;
const apiUrl = `http://127.0.0.1:${apiPort}`;

export default defineConfig({
  testDir: "./tests/e2e",
  use: {
    baseURL: webUrl,
    channel: process.env.PLAYWRIGHT_CHROMIUM_CHANNEL,
  },
  webServer: [
    {
      command: "npm run build && npm run start",
      url: webUrl + "/health",
      timeout: 120_000,
      env: {
        HOSTNAME: "127.0.0.1",
        PORT: "3100",
        SYNAPSEX_E2E: "1",
        SYNAPSEX_API_PORT: String(apiPort),
      },
    },
    {
      command: `uv run --locked uvicorn synapsex.bootstrap.app:app --host 127.0.0.1 --port ${apiPort}`,
      cwd: "../api",
      url: apiUrl + "/api/v1/health",
    },
  ],
});
