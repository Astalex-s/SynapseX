import { expect, test } from "@playwright/test";

test("requires reauthentication to reveal a credential and audits the result", async ({ request, baseURL }) => {
  const email = process.env.SYNAPSEX_E2E_IDENTITY_EMAIL;
  const password = process.env.SYNAPSEX_E2E_IDENTITY_PASSWORD;
  if (!baseURL || !email || !password || !process.env.SYNAPSEX_E2E_VAULT_ENABLED) {
    test.skip(true, "Requires a synthetic account, migrated database and vault keyring.");
    return;
  }
  const origin = new URL(baseURL).origin;
  expect((await request.post("/api/v1/session", { data: { email, password }, headers: { Origin: origin } })).status()).toBe(204);
  const session = await (await request.get("/api/v1/session")).json();
  const headers = { Origin: origin, "X-CSRF-Token": session.csrf_token };
  try {
    const [workspace] = await (await request.get("/api/v1/workspaces")).json();
    const root = `/api/v1/workspaces/${workspace.id}`;
    const value = "synthetic-web-credential";
    const created = await request.post(`${root}/vault`, { data: { label: "Synthetic credential", value }, headers });
    expect(created.status()).toBe(201);
    expect(await created.text()).not.toContain(value);
    const { id } = await created.json();
    const reveal = `${root}/vault/${id}/reveal`;
    expect((await request.post(reveal, { data: { password: "wrong-synthetic-password" }, headers })).status()).toBe(403);
    const opened = await request.post(reveal, { data: { password }, headers });
    expect(opened.status()).toBe(200);
    expect(opened.headers()["cache-control"]).toBe("no-store");
    expect(await opened.json()).toEqual({ value });
    const audit = await request.get(`${root}/audit`);
    expect(audit.status()).toBe(200);
    expect(await audit.text()).not.toContain(value);
    expect((await audit.json()).items).toEqual(expect.arrayContaining([
      expect.objectContaining({ action: "vault.reveal", result: "denied", object_id: id }),
      expect.objectContaining({ action: "vault.reveal", result: "success", object_id: id }),
    ]));
  } finally {
    expect((await request.delete("/api/v1/session", { headers })).status()).toBe(204);
  }
});
