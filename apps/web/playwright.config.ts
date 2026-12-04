import { defineConfig } from "@playwright/test";

const webUrl = "http://127.0.0.1:3100";
const apiPort = 8100;
const apiUrl = `http://127.0.0.1:${apiPort}`;
const stagedUrl = process.env.SYNAPSEX_E2E_URL;
const stagingPassword = process.env.SYNAPSEX_E2E_HTTP_PASSWORD;

export default defineConfig({
  testDir: "./tests/e2e",
  use: {
    baseURL: stagedUrl ?? webUrl,
    channel: process.env.PLAYWRIGHT_CHROMIUM_CHANNEL,
    httpCredentials: stagedUrl && stagingPassword
      ? { username: "staging", password: stagingPassword, origin: new URL(stagedUrl).origin }
      : undefined,
  },
  webServer: stagedUrl ? undefined : [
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
