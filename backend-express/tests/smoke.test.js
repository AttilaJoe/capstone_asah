import test, { before, after } from "node:test";
import assert from "node:assert/strict";

process.env.DATABASE_URL ||= "postgresql://test:test@127.0.0.1:5432/test_db";
process.env.JWT_SECRET ||= "test-only-secret-that-is-long-enough-for-hs256";
process.env.CORS_ORIGINS ||= "http://localhost:3000";

let server;
let baseUrl;

before(async () => {
  const { app } = await import("../src/app.js");
  server = app.listen(0);
  await new Promise((resolve) => server.once("listening", resolve));
  const address = server.address();
  baseUrl = `http://127.0.0.1:${address.port}`;
});

after(async () => {
  if (server) await new Promise((resolve) => server.close(resolve));
});

test("root returns the standard success envelope", async () => {
  const response = await fetch(baseUrl + "/");
  const body = await response.json();
  assert.equal(response.status, 200);
  assert.equal(body.success, true);
  assert.equal(body.data.version, "0.1.0");
});

test("protected API rejects requests without a bearer token", async () => {
  const response = await fetch(baseUrl + "/api/v1/pengepul");
  const body = await response.json();
  assert.equal(response.status, 401);
  assert.equal(body.success, false);
  assert.equal(body.error.code, "UNAUTHORIZED");
});

test("login validates required fields without touching the database", async () => {
  const response = await fetch(baseUrl + "/api/v1/auth/login", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({}),
  });
  const body = await response.json();
  assert.equal(response.status, 422);
  assert.equal(body.error.code, "VALIDATION_ERROR");
  assert.equal(body.error.details.length, 2);
});
