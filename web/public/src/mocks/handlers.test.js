import assert from "node:assert/strict";
import test from "node:test";
import { server } from "./node.js";
import { resetMockState } from "./handlers.js";
import {
  ADMIN_REQUEST_ID,
  GUEST_TOKEN,
  MATCH_TOKEN,
  REVIEW_CODE_TOKEN,
} from "./fixtures.js";

test.before(() => {
  server.listen({ onUnhandledRequest: "error" });
});

test.afterEach(() => {
  server.resetHandlers();
  resetMockState();
});

test.after(() => {
  server.close();
});

test("mock config, login, and signed-out account work without a backend", async () => {
  const config = await fetch("http://localhost/api/config").then((response) => response.json());
  assert.equal(config.dev_mode, true);
  assert.equal((await fetch("http://localhost/api/me")).status, 401);

  const failed = await fetch("http://localhost/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: "player@example.com", password: "wrong" }),
  });
  assert.equal(failed.status, 401);

  const login = await fetch("http://localhost/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: "player@example.com", password: "password" }),
  });
  assert.equal(login.status, 200);
  const me = await fetch("http://localhost/api/me").then((response) => response.json());
  assert.equal(me.email, "player@example.com");
});

test("mock guest submissions expose unit_v1 and match_v2 reports", async () => {
  const unit = await fetch(`http://localhost/api/submissions/${GUEST_TOKEN}`).then((response) => response.json());
  assert.equal(unit.coaching_pipeline, "unit_v1");
  assert.equal(unit.result.moments.length, 1);

  const match = await fetch(`http://localhost/api/submissions/${MATCH_TOKEN}`).then((response) => response.json());
  assert.equal(match.coaching_pipeline, "match_v2");
  assert.equal(match.match_report.match_summary.includes("last minute"), true);
});

test("mock checkout, review-code cooldown, and admin detail follow the contract", async () => {
  const checkout = await fetch(`http://localhost/api/submissions/${GUEST_TOKEN}/checkout`, {
    method: "POST",
  }).then((response) => response.json());
  assert.equal(checkout.url.startsWith("https://checkout.stripe.test/"), true);

  const created = await fetch("http://localhost/api/review-code-submissions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ turnstile_token: "dev", review_code: "ABCD-1234-EFGH-5678" }),
  }).then((response) => response.json());
  assert.equal(created.token, REVIEW_CODE_TOKEN);

  const cooldown = await fetch(`http://localhost/api/submissions/${REVIEW_CODE_TOKEN}/verify-contact`, {
    method: "POST",
  });
  assert.equal(cooldown.status, 429);
  const cooldownBody = await cooldown.json();
  assert.equal(cooldownBody.reason, "confirm_cooldown");

  await fetch("http://localhost/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: "admin@example.com", password: "password" }),
  });
  const overview = await fetch("http://localhost/api/admin/overview");
  assert.equal(overview.status, 200);
  const detail = await fetch(`http://localhost/api/admin/requests/${ADMIN_REQUEST_ID}`).then((response) => response.json());
  assert.equal(detail.submission_id, ADMIN_REQUEST_ID);
  assert.equal("resume_vision" in (detail.submission || {}), false);
});
