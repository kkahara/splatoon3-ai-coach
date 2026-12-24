import { http, HttpResponse } from "msw";
import {
  ADMIN_REQUEST_ID,
  GUEST_TOKEN,
  MATCH_TOKEN,
  OWNED_ID,
  REVIEW_CODE_TOKEN,
  UNPAID_TOKEN,
  adminAccount,
  adminOverview,
  adminRequestDetail,
  checkoutCreatedView,
  createSubmissionResponse,
  historyItems,
  matchV2View,
  playerAccount,
  publicConfig,
  reviewCodeCreated,
  reviewCodeView,
  unitV1View,
  unpaidView,
} from "./fixtures.js";

const state = {
  account: null,
  cooldownOnce: true,
};

function json(body, status = 200, headers) {
  return HttpResponse.json(body, { status, headers });
}

function requireAccount() {
  if (!state.account) {
    return json({ detail: "Log in to continue." }, 401);
  }
  return null;
}

function requireAdmin() {
  const denied = requireAccount();
  if (denied) {
    return denied;
  }
  if (state.account.role !== "admin") {
    return json({ detail: "not authorized" }, 403);
  }
  return null;
}

function guestView(token) {
  if (token === GUEST_TOKEN) return unitV1View;
  if (token === MATCH_TOKEN) return matchV2View;
  if (token === UNPAID_TOKEN) return unpaidView;
  if (token === REVIEW_CODE_TOKEN) return reviewCodeView;
  if (token === "guest-checkout-token") return checkoutCreatedView;
  return null;
}

export const handlers = [
  http.get("*/api/config", () => json(publicConfig)),
  http.post("*/api/funnel/page-view", () => json({ recorded: true })),
  http.post("*/api/contact", () => json({ ok: true })),

  http.get("*/api/me", () => {
    if (!state.account) {
      return json({ detail: "Log in to continue." }, 401);
    }
    return json(state.account);
  }),
  http.post("*/api/auth/login", async ({ request }) => {
    const body = await request.json();
    if (body.email === "admin@example.com" && body.password === "password") {
      state.account = adminAccount;
      return json({ name: adminAccount.name, email: adminAccount.email });
    }
    if (body.email === "player@example.com" && body.password === "password") {
      state.account = playerAccount;
      return json({ name: playerAccount.name, email: playerAccount.email });
    }
    return json({ detail: "Email or password is wrong." }, 401);
  }),
  http.post("*/api/auth/register", () => json({ sent: true })),
  http.post("*/api/auth/verify", () => {
    state.account = playerAccount;
    return json({ name: playerAccount.name, email: playerAccount.email });
  }),
  http.post("*/api/auth/forgot", () => json({ sent: true })),
  http.post("*/api/auth/reset", () => {
    state.account = playerAccount;
    return json({ name: playerAccount.name, email: playerAccount.email });
  }),
  http.post("*/api/auth/logout", () => {
    state.account = null;
    return json({ ok: true });
  }),
  http.put("*/api/me/notice-preference", async ({ request }) => {
    const denied = requireAccount();
    if (denied) return denied;
    const body = await request.json();
    return json({ notify_by_email: Boolean(body.enabled) });
  }),
  http.post("*/api/notices/confirm", () => json({ confirmed: true, review_path: `/review/${GUEST_TOKEN}` })),

  http.post("*/api/vouchers/validate", () => json({
    accepted: true,
    benefit_type: "free",
    amount_due_cents: 0,
    currency: "usd",
  })),
  http.post("*/api/submissions", () => json(createSubmissionResponse)),
  http.put("*/api/dev-upload/:grantId", () => json({ stored: true })),
  http.post("*/api/submissions/:token/uploaded", () => json(unitV1View)),
  http.get("*/api/submissions/:token", ({ params }) => {
    const view = guestView(params.token);
    return view ? json(view) : json({ detail: "not found" }, 404);
  }),
  http.post("*/api/submissions/:token/checkout", () => json({
    url: "https://checkout.stripe.test/session",
    paid: false,
    pending: false,
  })),
  http.post("*/api/submissions/:token/reconcile-payment", ({ params }) => {
    if (params.token === "guest-checkout-token") {
      return json(submissionPaid());
    }
    const view = guestView(params.token);
    return view ? json({ ...view, payment_state: "paid" }) : json({ detail: "not found" }, 404);
  }),
  http.post("*/api/submissions/:token/share", ({ params }) => json({
    review_path: `/review/share-${params.token}`,
  })),
  http.post("*/api/submissions/:token/feedback", () => json({ sent: true })),

  http.get("*/api/me/submissions", () => {
    const denied = requireAccount();
    if (denied) return denied;
    return json(historyItems);
  }),
  http.get("*/api/me/submissions/:id", ({ params }) => {
    const denied = requireAccount();
    if (denied) return denied;
    if (params.id !== OWNED_ID) return json({ detail: "not found" }, 404);
    return json(matchV2View);
  }),
  http.post("*/api/me/submissions/:id/checkout", () => json({
    url: "https://checkout.stripe.test/owned",
    paid: false,
    pending: false,
  })),
  http.post("*/api/me/submissions/:id/reconcile-payment", () => json(matchV2View)),
  http.post("*/api/me/submissions/:id/share", ({ params }) => json({
    review_path: `/review/share-${params.id}`,
  })),
  http.post("*/api/me/submissions/:id/feedback", () => json({ sent: true })),

  http.post("*/api/review-code-submissions", () => json(reviewCodeCreated)),
  http.post("*/api/review-code-submissions/validate-voucher", () => json({
    accepted: true,
    benefit_type: "free",
    amount_due_cents: 0,
    currency: "usd",
  })),
  http.post("*/api/submissions/:token/verify-contact", () => {
    if (state.cooldownOnce) {
      state.cooldownOnce = false;
      return json({
        detail: "Another confirmation email cannot be sent yet.",
        reason: "confirm_cooldown",
        confirm_mail_outcome: "cooldown",
        retry_after_seconds: 45,
      }, 429, { "Retry-After": "45" });
    }
    return json({
      notice_pending: true,
      confirm_mail_outcome: "sent",
      retry_after_seconds: null,
    });
  }),
  http.post("*/api/submissions/:token/contact-email", () => json({
    notice_pending: true,
    confirm_mail_outcome: "sent",
    retry_after_seconds: null,
  })),

  http.get("*/api/admin/overview", () => {
    const denied = requireAdmin();
    if (denied) return denied;
    return json(adminOverview);
  }),
  http.get("*/api/admin/requests/:id", ({ params }) => {
    const denied = requireAdmin();
    if (denied) return denied;
    if (params.id !== ADMIN_REQUEST_ID) return json({ detail: "not found" }, 404);
    return json(adminRequestDetail);
  }),
  http.get("*/api/admin/requests", () => {
    const denied = requireAdmin();
    if (denied) return denied;
    return json({ items: [adminRequestDetail], next_cursor: null });
  }),
  http.get("*/api/admin/users", () => requireAdmin() || json({ items: [], next_cursor: null })),
  http.get("*/api/admin/users/:id", () => requireAdmin() || json({ id: "user" })),
  http.get("*/api/admin/pipeline", () => requireAdmin() || json({ window: "24h" })),
  http.get("*/api/admin/failures", () => requireAdmin() || json({ items: [] })),
  http.get("*/api/admin/failures/summary", () => requireAdmin() || json({ groups: [] })),
  http.get("*/api/admin/coaching", () => requireAdmin() || json({})),
  http.get("*/api/admin/versions", () => requireAdmin() || json({})),
  http.get("*/api/admin/llm", () => requireAdmin() || json({})),
  http.get("*/api/admin/product", () => requireAdmin() || json({})),
  http.get("*/api/admin/price", () => requireAdmin() || json({
    price_cents: 500,
    currency: "usd",
    pricing_version: 1,
    account_uploads_per_hour: 5,
    guest_uploads_per_hour: 2,
    network_uploads_per_hour: 6,
    events: [],
  })),
  http.put("*/api/admin/price", () => requireAdmin() || json({ price_cents: 500 })),
  http.put("*/api/admin/upload-limit", () => requireAdmin() || json({
    account_uploads_per_hour: 5,
    guest_uploads_per_hour: 2,
    network_uploads_per_hour: 6,
  })),
  http.get("*/api/admin/worker-capacity", () => requireAdmin() || json({
    worker_key: "default",
    max_concurrent_jobs: 1,
    active_jobs: 0,
    min: 1,
    max: 4,
  })),
  http.put("*/api/admin/worker-capacity", () => requireAdmin() || json({
    worker_key: "default",
    max_concurrent_jobs: 1,
    active_jobs: 0,
    min: 1,
    max: 4,
  })),
  http.get("*/api/admin/reference/:reference", () => requireAdmin() || json({
    public_reference: "S3-ADMIN1",
    submission_id: ADMIN_REQUEST_ID,
  })),
  http.get("*/api/admin/recordings", () => requireAdmin() || json({ jobs: [], unpaid: [] })),
  http.get("*/api/admin/recordings/:id", () => requireAdmin() || json({ job: { version: 1 } })),
];

function submissionPaid() {
  return { ...checkoutCreatedView, payment_state: "paid", status: "queued", step: "queued" };
}

export function resetMockState() {
  state.account = null;
  state.cooldownOnce = true;
}

export function setMockAccount(account) {
  state.account = account;
}
