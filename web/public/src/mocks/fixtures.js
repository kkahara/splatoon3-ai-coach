/** Representative JSON fixtures for mock mode. Not a backend implementation. */

export const GUEST_TOKEN = "guest-review-token";
export const MATCH_TOKEN = "guest-match-token";
export const UNPAID_TOKEN = "guest-unpaid-token";
export const REVIEW_CODE_TOKEN = "guest-review-code-token";
export const OWNED_ID = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
export const ADMIN_REQUEST_ID = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

export const publicConfig = {
  turnstile_site_key: null,
  dev_mode: true,
  review_codes_enabled: true,
  max_video_bytes: 786432000,
  max_duration_seconds: 1800,
  retention_days: 30,
  feedback: true,
  price_cents: 500,
  currency: "usd",
  pricing_version: 1,
  payment_required: true,
};

export const signedOutAccount = null;

export const playerAccount = {
  name: "Player",
  email: "player@example.com",
  role: "user",
  notify_by_email: true,
};

export const adminAccount = {
  name: "Admin",
  email: "admin@example.com",
  role: "admin",
  notify_by_email: false,
};

export const unitV1Moment = {
  scenario_type: "DEATH_EPISODE",
  video_time: 42,
  statements: ["The local player died at 0:42."],
  assessment: "You were isolated when the fight started.",
  assessment_locale: "en",
  assessment_status: "validated",
  current_assessment_status: "validated",
  coaching_state: "recommendation",
  recommendations: ["Wait for a teammate before taking the next fight."],
  recommendations_locale: "en",
  frame: false,
  clip: false,
  heading: "Death at 0:42",
  marks: [],
  gaps: [],
  until_active_again: null,
  recovery_context: null,
  context: [],
  recording_times: ["0:42"],
};

export function submissionView(overrides = {}) {
  return {
    acquisition: null,
    status: "complete",
    step: "ready",
    created_at: "2026-12-20T12:00:00Z",
    expires_at: "2027-01-19T12:00:00Z",
    display_name: null,
    error: null,
    error_key: null,
    outcome: "coached",
    coaching_pipeline: "unit_v1",
    match_seconds: 300,
    locale: "en",
    result: { moments: [unitV1Moment], stale: false, stale_reason: null },
    match_report: null,
    payment_state: "paid",
    voucher_state: null,
    voucher_failure_reason: null,
    notice_pending: false,
    confirm_mail_dispatched: false,
    public_reference: "S3-MOCK01",
    ...overrides,
  };
}

export const unitV1View = submissionView();

export const matchV2View = submissionView({
  coaching_pipeline: "match_v2",
  result: null,
  match_report: {
    report_schema_version: "m4d-1",
    match_summary: "The match stayed close until the last minute.",
    key_moments: [
      {
        text: "A death at 0:42 left the approach uncovered.",
        role: "observation",
        frame: false,
        clip: false,
        video_time: 42,
      },
    ],
    strengths: [
      { text: "You returned to mid after respawning.", role: "observation" },
    ],
    improvement_opportunity: {
      text: "Take the next fight with a teammate nearby.",
      role: "interpretation",
    },
    next_match_advice: ["Check the roster before pushing."],
    limitations: ["Opponent positions were not observed."],
    lens: "holistic",
    prose_shows_english_original: false,
  },
});

export const unpaidView = submissionView({
  status: "received",
  step: "received",
  outcome: null,
  result: null,
  payment_state: "unpaid",
});

export const checkoutCreatedView = submissionView({
  status: "received",
  step: "received",
  outcome: null,
  result: null,
  payment_state: "checkout_created",
});

export const reviewCodeView = submissionView({
  status: "received",
  step: "received",
  outcome: null,
  result: null,
  payment_state: "unpaid",
  acquisition: {
    price_cents: 500,
    state: "pending_payment",
    contact_verified: false,
    customer_message: null,
    contact_email_masked: "p***@example.com",
    confirm_mail_dispatched: true,
    resend_retry_after_seconds: null,
    cancelled: false,
  },
});

export const historyItems = [
  {
    id: OWNED_ID,
    created_at: "2026-12-20T12:00:00Z",
    expires_at: "2027-01-19T12:00:00Z",
    status: "complete",
    step: "ready",
    display_status: "complete",
    display_name: "Saturday match",
    outcome: "coached",
    coaching_pipeline: "match_v2",
    battle_mode_id: "splat_zones",
    stage_id: "scorch_gorge",
    moment_count: 1,
  },
];

export const adminOverview = {
  requests: 12,
  completed: 9,
  failed: 1,
  processing_now: 1,
  queued_now: 1,
  active_users: 4,
  new_users: 2,
  uploads_confirmed: 10,
  median_job_elapsed_seconds: 180,
  median_processing_seconds: 150,
  volume: [{ hour: "2026-12-22T15:00:00Z", count: 2 }],
  stages: [{ stage: "analyze", count: 9, median_seconds: 80, p95_seconds: 120 }],
  recent_problems: [],
};

export const adminRequestDetail = {
  submission_id: ADMIN_REQUEST_ID,
  public_reference: "S3-ADMIN1",
  original_filename: "match.mp4",
  submission_state: "retained",
  user_email: "player@example.com",
  submission: {
    status: "failed",
    input_type: "video",
    outcome: null,
  },
  runs: [],
};

export const createSubmissionResponse = {
  token: GUEST_TOKEN,
  review_path: `/review/${GUEST_TOKEN}`,
  upload: {
    url: "/api/dev-upload/mock-grant",
    method: "PUT",
    headers: { "Content-Type": "video/mp4" },
    expires_at: "2026-12-22T23:00:00Z",
  },
  price_cents: 500,
  payment_required: true,
  voucher_state: null,
  notice_pending: false,
  confirm_mail_outcome: "not_required",
  confirm_mail_retry_after_seconds: null,
};

export const reviewCodeCreated = {
  token: REVIEW_CODE_TOKEN,
  submission_id: "cccccccccccccccccccccccccccccccc",
  review_path: `/review/${REVIEW_CODE_TOKEN}`,
  payment_required: true,
  price_cents: 500,
  notice_pending: true,
  voucher_state: null,
  confirm_mail_outcome: "sent",
  confirm_mail_retry_after_seconds: null,
};
