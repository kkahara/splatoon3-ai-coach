import { apiUrl } from "./apiBase.js";

/** Fetch helpers. They never log the review token. */

export async function loadConfig() {
  const response = await fetch(apiUrl("/api/config"));
  if (!response.ok) {
    throw new Error("The coaching site is unavailable.");
  }
  return response.json();
}

export async function validateVoucher(code) {
  const response = await fetch(apiUrl("/api/vouchers/validate"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
  });
  return read(response, "That voucher code was not recognized.");
}

export async function createSubmission(body) {
  const response = await fetch(apiUrl("/api/submissions"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return read(response, "The submission was not accepted.");
}

export function uploadVideo(upload, file, onProgress = () => {}) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open(upload.method, upload.url);
    for (const [name, value] of Object.entries(upload.headers || {})) {
      request.setRequestHeader(name, value);
    }
    request.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) {
        onProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)));
      }
    });
    request.addEventListener("load", () => {
      if (request.status >= 200 && request.status < 300) {
        resolve();
      } else {
        reject(new Error("The video upload did not finish."));
      }
    });
    request.addEventListener("error", () => reject(new Error("The video upload did not finish.")));
    request.addEventListener("abort", () => reject(new Error("The video upload did not finish.")));
    request.send(file);
  });
}

export async function recordPageView() {
  const response = await fetch(apiUrl("/api/funnel/page-view"), { method: "POST" });
  if (!response.ok) {
    throw new Error("The coaching site is unavailable.");
  }
  return response.json();
}

export async function openCheckout(token) {
  const response = await fetch(apiUrl(`/api/submissions/${encodeURIComponent(token)}/checkout`), {
    method: "POST",
  });
  return readCheckout(response);
}

export async function openOwnedCheckout(id) {
  const response = await fetch(apiUrl(`/api/me/submissions/${encodeURIComponent(id)}/checkout`), {
    method: "POST",
  });
  return readCheckout(response);
}

/** One-shot Stripe session reconcile while payment_state is checkout_created. */
export async function reconcilePayment(token) {
  const response = await fetch(
    apiUrl(`/api/submissions/${encodeURIComponent(token)}/reconcile-payment`),
    { method: "POST" },
  );
  return read(response, "Payment status could not be refreshed.");
}

export async function reconcileOwnedPayment(id) {
  const response = await fetch(
    apiUrl(`/api/me/submissions/${encodeURIComponent(id)}/reconcile-payment`),
    { method: "POST" },
  );
  return read(response, "Payment status could not be refreshed.");
}

async function readCheckout(response) {
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || "Checkout could not be opened.");
  }
  return payload;
}

export async function markUploaded(token) {
  const response = await fetch(apiUrl(`/api/submissions/${encodeURIComponent(token)}/uploaded`), {
    method: "POST",
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || "The video could not be checked.");
  }
  return payload;
}

async function read(response, fallback) {
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload.detail;
    const error = new Error(typeof detail === "string" ? detail : fallback);
    error.reason = typeof payload.reason === "string" ? payload.reason : "";
    throw error;
  }
  return payload;
}

export async function sendContact(body) {
  const response = await fetch(apiUrl("/api/contact"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return read(response, "The message could not be sent. Try again later.");
}

export async function loadAccount() {
  const response = await fetch(apiUrl("/api/me"));
  if (response.status === 401 || response.status === 404 || response.status === 503) {
    return null;
  }
  return read(response, "The coaching site is unavailable.");
}

export async function registerAccount(body) {
  const response = await fetch(apiUrl("/api/auth/register"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return read(response, "The account was not created.");
}

const verifyRequests = new Map();

export function verifyAccount(token) {
  if (!verifyRequests.has(token)) {
    const pending = fetch(apiUrl("/api/auth/verify"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    })
      .then((response) => read(response, "That link is no longer valid."))
      .finally(() => verifyRequests.delete(token));
    verifyRequests.set(token, pending);
  }
  return verifyRequests.get(token);
}

export async function loginAccount(body) {
  let response;
  try {
    response = await fetch(apiUrl("/api/auth/login"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("The coaching site is unavailable.");
  }
  return read(response, "Email or password is wrong.");
}

export async function forgotPassword(email) {
  const response = await fetch(apiUrl("/api/auth/forgot"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
  });
  return read(response, "The reset link was not sent.");
}

export async function resetPassword(body) {
  const response = await fetch(apiUrl("/api/auth/reset"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return read(response, "That link is no longer valid.");
}

export async function logoutAccount() {
  const response = await fetch(apiUrl("/api/auth/logout"), { method: "POST" });
  return read(response, "Log out did not finish.");
}

export async function confirmNotices(token) {
  const response = await fetch(apiUrl("/api/notices/confirm"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
  });
  return read(response, "This link is no longer valid.");
}

export async function saveNoticePreference(enabled) {
  const response = await fetch(apiUrl("/api/me/notice-preference"), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  return read(response, "The coaching site is unavailable.");
}

export async function loadHistory() {
  const response = await fetch(apiUrl("/api/me/submissions"));
  return read(response, "Past coaching is unavailable.");
}

export async function shareOwnedReview(id) {
  const response = await fetch(apiUrl(`/api/me/submissions/${encodeURIComponent(id)}/share`), {
    method: "POST",
  });
  const payload = await read(response, "The review link was not created.");
  return payload.review_path;
}

/** Mint a read-only share path from the guest primary write token (never redistributes it). */
export async function shareGuestReview(token) {
  const response = await fetch(apiUrl(`/api/submissions/${encodeURIComponent(token)}/share`), {
    method: "POST",
  });
  const payload = await read(response, "The review link was not created.");
  return payload.review_path;
}

export async function sendFeedback({ token, id, body }) {
  const path = id
    ? `/api/me/submissions/${encodeURIComponent(id)}/feedback`
    : `/api/submissions/${encodeURIComponent(token)}/feedback`;
  const response = await fetch(apiUrl(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ body }),
  });
  return read(response, "Feedback was not saved.");
}

function localeQuery(locale) {
  return locale && locale !== "en" ? `?locale=${encodeURIComponent(locale)}` : "";
}

export async function loadOwnedSubmission(id, locale) {
  const response = await fetch(
    apiUrl(`/api/me/submissions/${encodeURIComponent(id)}${localeQuery(locale)}`),
  );
  return read(response, "This review was not found.");
}

export async function loadSubmission(token, locale) {
  const response = await fetch(
    apiUrl(`/api/submissions/${encodeURIComponent(token)}${localeQuery(locale)}`),
  );
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const missing = response.status === 404;
    throw new Error(missing ? "This review was not found." : payload.detail || "This review was not found.");
  }
  return payload;
}

const ADMIN_QUERY_LIMIT = 100;

function boundedAdminQuery({ q = "", cursor = "", limit = 25, ...filters } = {}) {
  const query = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (value != null && String(value).trim()) {
      query.set(key, String(value).trim().slice(0, 100));
    }
  });
  const search = String(q).trim().slice(0, 200);
  const pageCursor = String(cursor).trim().slice(0, 1000);
  if (search) {
    query.set("q", search);
  }
  if (pageCursor) {
    query.set("cursor", pageCursor);
  }
  const requested = Number.parseInt(limit, 10);
  query.set("limit", String(Math.min(ADMIN_QUERY_LIMIT, Math.max(1, requested || 25))));
  return query.toString();
}

export async function loadAdminPipeline(options = {}) {
  const query = boundedAdminQuery(options);
  const response = await fetch(apiUrl(`/api/admin/pipeline?${query}`));
  return read(response, "Pipeline metrics are unavailable.");
}

export async function loadAdminPipelineFailures(options = {}) {
  const query = boundedAdminQuery(options);
  const response = await fetch(apiUrl(`/api/admin/failures?${query}`));
  return read(response, "Pipeline failure records are unavailable.");
}

export async function loadAdminCoaching(options = {}) {
  const query = boundedAdminQuery(options);
  const response = await fetch(apiUrl(`/api/admin/coaching?${query}`));
  return read(response, "Coaching metrics are unavailable.");
}

export async function loadAdminVersions(options = {}) {
  const query = boundedAdminQuery(options);
  const response = await fetch(apiUrl(`/api/admin/versions?${query}`));
  return read(response, "Version metrics are unavailable.");
}

export async function loadAdminLlm(options = {}) {
  const query = boundedAdminQuery(options);
  const response = await fetch(apiUrl(`/api/admin/llm?${query}`));
  return read(response, "LLM metrics are unavailable.");
}

export async function loadAdminOverview() {
  const response = await fetch(apiUrl("/api/admin/overview"));
  return read(response, "Admin overview is unavailable.");
}

export async function loadAdminPrice() {
  const response = await fetch(apiUrl("/api/admin/price"));
  return read(response, "The analysis price is unavailable.");
}

export async function saveAdminPrice(priceCents) {
  const response = await fetch(apiUrl("/api/admin/price"), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ price_cents: priceCents }),
  });
  return read(response, "The analysis price was not saved.");
}

/** Only the fields present are changed; null restores a guest or network default. */
export async function saveAdminUploadLimits(changes) {
  const response = await fetch(apiUrl("/api/admin/upload-limit"), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(changes),
  });
  return read(response, "The upload limits were not saved.");
}

export async function loadAdminWorkerCapacity() {
  const response = await fetch(apiUrl("/api/admin/worker-capacity"));
  return read(response, "Worker capacity is unavailable.");
}

export async function saveAdminWorkerCapacity(maxConcurrentJobs) {
  const response = await fetch(apiUrl("/api/admin/worker-capacity"), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ max_concurrent_jobs: maxConcurrentJobs }),
  });
  return read(response, "Worker capacity was not saved.");
}

export async function loadAdminRequests(options = {}) {
  const query = boundedAdminQuery(options);
  const response = await fetch(apiUrl(`/api/admin/requests?${query}`));
  return read(response, "Requests are unavailable.");
}

export async function loadAdminRequest(id) {
  const response = await fetch(apiUrl(`/api/admin/requests/${encodeURIComponent(id)}`));
  return read(response, "This request was not found.");
}

export async function retryAdminRequest(id, note) {
  return read(await fetch(apiUrl(`/api/admin/requests/${encodeURIComponent(id)}/retry`), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  }), "This submission could not be retried.");
}

export async function loadAdminReference(reference) {
  const response = await fetch(apiUrl(`/api/admin/reference/${encodeURIComponent(reference)}`));
  return read(response, "No submission has that reference.");
}

export async function loadAdminUsers(options = {}) {
  const query = boundedAdminQuery(options);
  const response = await fetch(apiUrl(`/api/admin/users?${query}`));
  return read(response, "Users are unavailable.");
}

export async function loadAdminUser(id) {
  const response = await fetch(apiUrl(`/api/admin/users/${encodeURIComponent(id)}`));
  return read(response, "This user was not found.");
}

export async function createReviewCodeSubmission(body) {
  return read(await fetch(apiUrl("/api/review-code-submissions"), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }), "The review-code submission was not accepted.");
}

export async function validateReviewVoucher(code) {
  return read(await fetch(apiUrl("/api/review-code-submissions/validate-voucher"), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }),
  }), "That voucher code was not recognized.");
}

export async function resendReviewContact(token) {
  const response = await fetch(apiUrl(`/api/submissions/${encodeURIComponent(token)}/verify-contact`), {
    method: "POST",
  });
  if (response.status === 429) {
    const payload = await response.clone().json().catch(() => ({}));
    if (payload.reason === "confirm_cooldown") {
      return {
        confirm_mail_outcome: "cooldown",
        cooldown_seconds: Number(payload.retry_after_seconds) || 0,
      };
    }
  }
  return read(response, "The verification message could not be sent.");
}

export async function changeReviewContact(token, email) {
  return read(await fetch(apiUrl(`/api/submissions/${encodeURIComponent(token)}/contact-email`), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }),
  }), "The email address could not be changed.");
}

export async function loadRecordings() {
  return read(await fetch(apiUrl("/api/admin/recordings")), "Recording queue unavailable.");
}

export async function loadRecording(id) {
  return read(await fetch(apiUrl(`/api/admin/recordings/${encodeURIComponent(id)}`)), "Recording job unavailable.");
}

export async function requestRecordingUpload(id, body) {
  return read(await fetch(apiUrl(`/api/admin/recordings/${encodeURIComponent(id)}/upload`), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }), "The recording upload was not granted.");
}

/** PUT an operator recording. "already_stored": this attempt's file is already in storage. */
export async function putRecording(upload, file) {
  let response;
  try {
    response = await fetch(upload.url, { method: upload.method, headers: upload.headers, body: file });
  } catch {
    throw new Error("The browser lost contact with storage, so it cannot tell whether the file arrived. Storage may not allow uploads from this site. Until the link expires, choose Check upload again, or retry with a file of the same type and size.");
  }
  if (response.status === 412) return "already_stored";
  if (!response.ok) throw new Error(`Storage refused the upload (HTTP ${response.status}).`);
  return "stored";
}

export async function cancelRecordingUpload(id, body) {
  return read(await fetch(apiUrl(`/api/admin/recordings/${encodeURIComponent(id)}/upload/cancel`), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }), "The upload could not be cancelled.");
}

export async function confirmRecordingUpload(id, body) {
  return read(await fetch(apiUrl(`/api/admin/recordings/${encodeURIComponent(id)}/upload/confirm`), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }), "The uploaded recording could not be verified.");
}

export async function closeUnpaidRecording(id, body) {
  return read(await fetch(apiUrl(`/api/admin/recordings/${encodeURIComponent(id)}/close-unpaid`), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }), "The unpaid request could not be closed.");
}

export async function recordingAction(id, body) {
  return read(await fetch(apiUrl(`/api/admin/recordings/${encodeURIComponent(id)}/actions`), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }), "Recording job could not be updated.");
}
