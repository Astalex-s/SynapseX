import { expect, test } from "@playwright/test";

test("retries inbox creation and rejects a stale edit from the browser origin", async ({ request, baseURL }) => {
  const email = process.env.SYNAPSEX_E2E_IDENTITY_EMAIL;
  const password = process.env.SYNAPSEX_E2E_IDENTITY_PASSWORD;
  if (!baseURL || !email || !password) {
    test.skip(true, "Requires a synthetic account on a migrated database.");
    return;
  }
  const origin = new URL(baseURL).origin;
  const loggedIn = await request.post("/api/v1/session", { data: { email, password }, headers: { Origin: origin } });
  expect(loggedIn.status()).toBe(204);
  const session = await (await request.get("/api/v1/session")).json();
  const headers = { Origin: origin, "X-CSRF-Token": session.csrf_token };
  try {
    const [workspace] = await (await request.get("/api/v1/workspaces")).json();
    const url = `/api/v1/workspaces/${workspace.id}/inbox`;
    const options = {
      data: { body: "Synthetic inbox acceptance record" },
      headers: { ...headers, "Idempotency-Key": crypto.randomUUID() },
    };
    const created = await request.post(url, options);
    expect(created.status()).toBe(201);
    const replay = await request.post(url, options);
    expect(replay.status()).toBe(201);
    expect(await replay.json()).toEqual(await created.json());
    const path = created.headers().location;
    const edit = { headers: { ...headers, "If-Match": created.headers().etag }, data: { body: "Edited" } };
    expect((await request.patch(path, edit)).status()).toBe(200);
    const stale = await request.patch(path, edit);
    expect(stale.status()).toBe(409);
    expect((await stale.json()).code).toBe("version_conflict");
  } finally {
    expect((await request.delete("/api/v1/session", { headers })).status()).toBe(204);
  }
});
