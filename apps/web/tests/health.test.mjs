import assert from "node:assert/strict";
import { test } from "node:test";
import { GET } from "../src/app/health/route.ts";

test("web liveness returns HTTP 200 without caching", async () => {
  const response = GET();

  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(await response.json(), { status: "ok" });
});
