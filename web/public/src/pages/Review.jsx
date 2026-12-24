import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { LocaleLink as Link } from "../LocaleLink.jsx";
import { AccountBar } from "../AccountBar.jsx";
import {
  loadAccount,
  loadConfig,
  loadHistory,
  loadOwnedSubmission,
  loadSubmission,
  openCheckout,
  openOwnedCheckout,
  reconcileOwnedPayment,
  reconcilePayment,
  sendFeedback,
  shareGuestReview,
  shareOwnedReview,
} from "../api.js";
import { useLocale, useT } from "../i18n/LocaleContext.jsx";
import {
  coachAttempted,
  evidenceLines,
  failureMessageKey,
  formatDate,
  formatRemaining,
  mediaResourceUrl,
  momentAnchor,
  nextGameTips,
  nextMediaErrorState,
  reachedStep,
  REVIEW_STEPS,
  shownObservation,
  splitMoments,
} from "./reviewMoments.js";
import { ReviewCodeStatus } from "./ReviewCodeStatus.jsx";
import { stageThumbnail } from "../stageThumbnails.js";
import {
  awaitingPayment,
  paidAwaitingContact,
  paymentConfirming,
  paymentOffered,
  reviewExpired,
  reviewHeadingKey,
  showsAnalysisProgress,
  unpaidAwaitingContact,
  voucherFallbackKey,
  voucherPending,
} from "./reviewPayment.js";
import {
  emptyOutcome,
  matchReportDisplay,
  matchSharePreview,
  showMatchReport,
  showMatchReportUnavailable,
  showUnitResult,
} from "./matchReportReview.js";

export function ReviewPage() {
  const { token, id } = useParams();
  const owned = Boolean(id);
  const t = useT();
  const { locale } = useLocale();
  const [view, setView] = useState(null);
  const [config, setConfig] = useState(null);
  const [account, setAccount] = useState(null);
  const [historyIdentity, setHistoryIdentity] = useState(null);
  const [error, setError] = useState("");
  const [payError, setPayError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [copied, setCopied] = useState(false);
  const [initialLoading, setInitialLoading] = useState(true);
  const reconciled = useRef(false);
  const matchModeId = view?.battle_mode_id || historyIdentity?.battle_mode_id;
  const matchStageId = view?.stage_id || historyIdentity?.stage_id;
  const matchMode = matchLabel(t, "mode", matchModeId);
  const matchStage = matchLabel(t, "stage", matchStageId);
  const matchThumbnail = stageThumbnail(matchStageId);
  const matchIdentity = { mode: matchMode, stage: matchStage, thumbnail: matchThumbnail };
  const reviewCreatedAt = view?.created_at;

  useEffect(() => {
    loadConfig().then(setConfig).catch(() => setConfig(null));
    loadAccount().then(setAccount).catch(() => setAccount(null));
  }, []);

  useEffect(() => {
    const canLookUpIdentity = owned || (account && reviewCreatedAt);
    if (!canLookUpIdentity) {
      setHistoryIdentity(null);
      return undefined;
    }
    setHistoryIdentity(null);
    let stopped = false;
    loadHistory()
      .then((items) => {
        if (stopped) {
          return;
        }
        const match = owned
          ? items.find((item) => String(item.id) === String(id))
          : items.find(
              (item) => Date.parse(item.created_at) === Date.parse(reviewCreatedAt),
            );
        setHistoryIdentity(
          match
            ? { battle_mode_id: match.battle_mode_id, stage_id: match.stage_id }
            : null,
        );
      })
      .catch(() => {
        if (!stopped) {
          setHistoryIdentity(null);
        }
      });
    return () => {
      stopped = true;
    };
  }, [owned, id, account, reviewCreatedAt]);

  useEffect(() => {
    reconciled.current = false;
  }, [token, id, owned]);

  useEffect(() => {
    let stopped = false;
    setInitialLoading(true);
    async function poll() {
      try {
        const next = owned
          ? await loadOwnedSubmission(id, locale)
          : await loadSubmission(token, locale);
        if (!stopped) {
          setView(next);
          setError("");
          if (next.payment_state === "paid") {
            setConfirming(false);
          }
        }
        return next;
      } catch (exc) {
        if (!stopped) {
          setError(exc.message);
        }
        return null;
      } finally {
        if (!stopped) {
          setInitialLoading(false);
        }
      }
    }
    async function maybeReconcile(next) {
      if (
        stopped
        || reconciled.current
        || !next
        || next.payment_state !== "checkout_created"
      ) {
        return next;
      }
      reconciled.current = true;
      try {
        const paid = owned
          ? await reconcileOwnedPayment(id)
          : await reconcilePayment(token);
        if (!stopped && paid?.payment_state) {
          setView(paid);
          if (paid.payment_state === "paid") {
            setConfirming(false);
          }
          return paid;
        }
      } catch {
        /* Keep polling; Stripe may still be settling. */
      }
      return next;
    }
    let timer = null;
    async function loop() {
      const loaded = await poll();
      const next = await maybeReconcile(loaded);
      const status = next?.status || "failed";
      if (!stopped && !["complete", "failed", "expired"].includes(status)) {
        timer = setTimeout(loop, 3000);
      }
    }
    loop();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [token, id, owned, locale]);

  async function pay() {
    if (!token && !owned) {
      return;
    }
    if (paymentConfirming(view, confirming)) {
      return;
    }
    setPayError("");
    try {
      const checkout = owned ? await openOwnedCheckout(id) : await openCheckout(token);
      if (checkout.url) {
        window.location.assign(checkout.url);
        return;
      }
      if (checkout.pending || checkout.paid) {
        setConfirming(true);
      }
    } catch (exc) {
      setPayError(exc.message);
    }
  }

  async function copyLink() {
    try {
      const path = owned
        ? await shareOwnedReview(id)
        : await shareGuestReview(token);
      const link = `${window.location.origin}${path}`;
      if (copyWithSelection(link)) {
        setCopied(true);
        return;
      }
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(link);
        setCopied(true);
      }
    } catch (exc) {
      setError(exc.message);
    }
  }

  return (
    <main className="sheet">
      <AccountBar account={account} onChange={setAccount} />
      <p className="brand">{t("brand")}</p>
      <h1>{t(reviewHeadingKey(view))}</h1>
      {voucherPending(view) && view?.acquisition && !view.acquisition.contact_verified ? (
        <div className="notice-callout" role="status">
          <p><strong>{t("review.email_confirmation_lead")}</strong></p>
          <p>{t("review.email_confirmation_body")}</p>
        </div>
      ) : null}
      {paidAwaitingContact(view) ? (
        <div className="notice-callout" role="status">
          <p>{t("review.paid_email_confirmation_body")}</p>
        </div>
      ) : null}
      {unpaidAwaitingContact(view) ? (
        <div className="notice-callout" role="status">
          <p>{t("review.email_before_payment_body")}</p>
        </div>
      ) : null}
      {view?.notice_pending && view?.confirm_mail_dispatched ? (
        <p className="note">{t("review.notice_pending")}</p>
      ) : null}
      {view?.notice_pending && !view?.confirm_mail_dispatched ? (
        <p className="note">{t("review_code.verify_not_sent")}</p>
      ) : null}
      {reviewExpired(view) ? null : (
        <ReviewLink
          view={view}
          locale={locale}
          copied={copied}
          onCopy={copyLink}
          shared={!owned}
        />
      )}
      {error ? <p className="error">{error}</p> : null}
      {payError ? <p className="error">{payError}</p> : null}
      {view?.error && view.acquisition?.state !== "expired" ? (
        <p className="error">
          {failureMessageKey(view) ? t(failureMessageKey(view)) : view.error}
        </p>
      ) : null}
      {voucherFallbackKey(view) ? (
        <p className="error">{t(voucherFallbackKey(view))}</p>
      ) : null}
      {(token || owned) && paymentOffered(view) && (!view?.acquisition || view.acquisition.contact_verified) ? (
        <p>
          <button
            type="button"
            onClick={pay}
            disabled={paymentConfirming(view, confirming)}
          >
            {t("review.pay")}
          </button>
        </p>
      ) : null}
      <ReviewCodeStatus view={view} token={token} />
      {paymentConfirming(view, confirming) ? (
        <p className="note">{t("review.waiting_payment")}</p>
      ) : null}
      {initialLoading && !error ? (
        <p className="review-loading" role="status">
          <span className="spinner review-loading-spinner" aria-hidden="true" />
          {t("review.loading")}
        </p>
      ) : null}
      {showsAnalysisProgress(view) && !initialLoading ? <ReviewProgress view={view} /> : null}
      {emptyOutcome(view) ? (
        <p className="note">
          {t(view.outcome === "no_deaths" ? "review.no_deaths" : "review.no_moments")}
        </p>
      ) : null}
      {showUnitResult(view) && !initialLoading ? (
        <Result
          frameBase={owned ? `/api/me/submissions/${id}` : `/api/submissions/${token}`}
          moments={view.result?.moments || []}
          stale={Boolean(view.result?.stale)}
          locale={locale}
          matchIdentity={matchIdentity}
        />
      ) : null}
      {showMatchReport(view) && !initialLoading ? (
        <MatchReportResult
          report={view.match_report}
          frameBase={owned ? `/api/me/submissions/${id}` : `/api/submissions/${token}`}
          matchIdentity={matchIdentity}
        />
      ) : null}
      {showMatchReportUnavailable(view) && !initialLoading ? (
        <p className="note">{t("review.match_report_unavailable")}</p>
      ) : null}
      {view?.status === "complete" && config?.feedback ? (
        <section className="review-feedback" aria-label={t("feedback.label")}>
          <FeedbackForm owned={owned} token={token} id={id} />
        </section>
      ) : null}
      {showUnitResult(view) ? (
        <ShareReview
          moments={view.result?.moments || []}
          frameBase={owned ? `/api/me/submissions/${id}` : `/api/submissions/${token}`}
          matchSeconds={view.match_seconds}
          owned={owned}
          id={id}
          token={token}
        />
      ) : null}
      {showMatchReport(view) || showMatchReportUnavailable(view) ? (
        <ShareReview
          pipeline="match_v2"
          matchSummary={view.match_report?.match_summary}
          owned={owned}
          id={id}
          token={token}
        />
      ) : null}
      <SupportReference reference={view?.public_reference} />
      <p className="again">
        {owned ? (
          <>
            <Link to="/coaching">{t("account.past_coaching")}</Link>
            {" · "}
          </>
        ) : null}
        <Link to="/">{t("review.submit_another")}</Link>
      </p>
    </main>
  );
}

function matchLabel(t, kind, id) {
  if (!id) return "";
  const key = `match.${kind}.${id}`;
  const label = t(key);
  return label === key ? "" : label;
}

function ShareReview({
  moments = [],
  frameBase,
  matchSeconds,
  owned,
  id,
  token,
  pipeline = "unit_v1",
  matchSummary,
}) {
  const t = useT();
  const shareTitle = t("share.card_title");
  const panel = useRef(null);
  const [url, setUrl] = useState("");
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const matchShare = pipeline === "match_v2";
  const frameIndex = matchShare ? -1 : moments.findIndex((moment) => moment.frame);
  const previewLine = matchShare
    ? matchSharePreview(matchSummary, t)
    : momentLine(moments.length, matchSeconds, t);
  const native = typeof navigator !== "undefined" && typeof navigator.share === "function";

  useEffect(() => {
    const node = panel.current;
    if (open && url && node && !node.open) {
      node.showModal();
    }
  }, [open, url]);

  async function openPanel() {
    setCopied(false);
    setError("");
    try {
      const path = owned
        ? await shareOwnedReview(id)
        : await shareGuestReview(token);
      setUrl(`${window.location.origin}${path}`);
      setOpen(true);
    } catch (exc) {
      setError(exc.message);
    }
  }

  function markCopied() {
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  }

  function copyReview() {
    if (!url) {
      return;
    }
    if (copyWithSelection(url)) {
      markCopied();
      return;
    }
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(url).then(markCopied).catch(() => {});
    }
  }

  function shareMore() {
    navigator.share({ title: shareTitle, text: t("share.card_text"), url }).catch(() => {});
  }

  return (
    <section className="share">
      <h2>{t("share.heading")}</h2>
      <p>{t("share.prompt")}</p>
      <button type="button" className="secondary" onClick={openPanel}>
        {t("share.button")}
      </button>
      {error ? <p className="error">{error}</p> : null}
      <p className="note">{t("share.anyone")}</p>
      <dialog className="share-panel" ref={panel} onClose={() => setOpen(false)}>
        <h3>{t("share.panel_title")}</h3>
        <p>{t("share.panel_text")}</p>
        <button type="button" onClick={copyReview} disabled={!url}>
          {copied ? t("share.link_copied") : t("review.copy_link")}
        </button>
        <div className="share-actions">
          <a href={shareHref("x", url, shareTitle)} target="_blank" rel="noreferrer">
            X
          </a>
          <a href={shareHref("facebook", url, shareTitle)} target="_blank" rel="noreferrer">
            Facebook
          </a>
          {native ? (
            <button type="button" onClick={shareMore}>
              {t("share.more")}
            </button>
          ) : null}
        </div>
        <p className="note">{t("share.ready")}</p>
        <div className="share-preview">
          <strong>{shareTitle}</strong>
          <p>{previewLine}</p>
          <p>{t("share.evidence")}</p>
          {frameIndex >= 0 ? (
            <img alt="" src={`${frameBase}/moments/${frameIndex}/frame`} />
          ) : null}
        </div>
        <button type="button" className="linkish" onClick={() => panel.current?.close()}>
          {t("share.close")}
        </button>
      </dialog>
    </section>
  );
}

function shareHref(kind, url, title) {
  if (!url) {
    return undefined;
  }
  if (kind === "x") {
    const text = encodeURIComponent(title);
    return `https://twitter.com/intent/tweet?text=${text}&url=${encodeURIComponent(url)}`;
  }
  return `https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(url)}`;
}

function momentLine(count, matchSeconds, t) {
  const label = count === 1 ? t("share.moments_one") : t("share.moments_many", { count });
  if (matchSeconds == null) {
    return label;
  }
  return t("share.moments_match", { label, time: formatMatch(matchSeconds) });
}

function formatMatch(seconds) {
  const whole = Math.max(0, Math.floor(Number(seconds) || 0));
  const minutes = Math.floor(whole / 60);
  const secs = String(whole % 60).padStart(2, "0");
  return `${minutes}:${secs}`;
}

function FeedbackForm({ owned, token, id }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (sent) {
    return <p>{t("feedback.thanks")}</p>;
  }
  if (!open) {
    return (
      <p className="again">
        <button type="button" className="linkish" onClick={() => setOpen(true)}>
          {t("feedback.label")}
        </button>
      </p>
    );
  }

  async function onSubmit(event) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      await sendFeedback(owned ? { id, body: text } : { token, body: text });
      setSent(true);
    } catch (exc) {
      setError(exc.message);
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit}>
      <label>
        {t("feedback.label")}
        <textarea
          value={text}
          maxLength={2000}
          rows={4}
          onChange={(event) => setText(event.target.value)}
          required
        />
      </label>
      {error ? <p className="error">{error}</p> : null}
      <button type="submit" disabled={busy}>
        {busy ? t("common.sending") : t("feedback.send")}
      </button>
    </form>
  );
}

function ReviewLink({ view, locale, copied, onCopy, shared }) {
  const t = useT();
  const date = view?.status === "complete" ? formatDate(view.expires_at, locale) : null;
  return (
    <p className="review-link">
      <span>{date ? t("review.saved_until", { date }) : t("review.keep_link")}</span>
      <button type="button" className="linkish" onClick={onCopy}>
        {copied ? t("review.copied") : t("review.copy_link")}
      </button>
      {copied && shared ? (
        <span className="review-link-note" role="status">
          {t("share.anyone")}
        </span>
      ) : null}
    </p>
  );
}

function SupportReference({ reference }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  if (!reference) {
    return null;
  }

  function copy() {
    if (copyWithSelection(reference)) {
      setCopied(true);
      return;
    }
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(reference).then(() => setCopied(true)).catch(() => {});
    }
  }

  return (
    <p className="review-link support-reference">
      <span>
        {t("review.support_reference")}: <code>{reference}</code>
      </span>
      <button type="button" className="linkish" onClick={copy}>
        {copied ? t("review.copied") : t("review.copy_reference")}
      </button>
      <span className="review-link-note">{t("review.support_reference_note")}</span>
    </p>
  );
}

function ReviewProgress({ view }) {
  const t = useT();
  const [historyOpen, setHistoryOpen] = useState(false);
  const reached = view ? reachedStep(view) : 0;
  const spinning = Boolean(view)
    && !awaitingPayment(view)
    && !["complete", "failed", "expired"].includes(view.status);
  const steps = <ProgressSteps reached={reached} spinning={spinning} />;
  if (view?.status !== "complete") {
    return steps;
  }
  return (
    <div className="progress-done">
      <div className="progress-summary">
        <span>
          <span aria-hidden="true">✓ </span>
          {t("review.progress.complete")}
        </span>
        <details onToggle={(event) => setHistoryOpen(event.currentTarget.open)}>
          <summary>
            {t(historyOpen ? "review.progress.hide_details" : "review.progress.details")}
          </summary>
          {steps}
        </details>
      </div>
    </div>
  );
}

function ProgressSteps({ reached, spinning }) {
  const t = useT();
  return (
    <ol className="progress">
      {REVIEW_STEPS.map((step, index) => {
        const state = index < reached ? "done" : spinning && index === reached ? "current" : "pending";
        return (
          <li
            key={step}
            className={`progress-step ${state}`}
            aria-current={state === "current" ? "step" : undefined}
          >
            {state === "current" ? (
              <span className="spinner" role="status" aria-label={t("review.in_progress")} />
            ) : (
              <span className="progress-mark" aria-hidden="true">
                {state === "done" ? "✓" : ""}
              </span>
            )}
            <span>{t(`review.step.${step}`)}</span>
          </li>
        );
      })}
    </ol>
  );
}

function Result({ frameBase, moments, stale, locale, matchIdentity }) {
  const t = useT();
  const { key: coached, other } = splitMoments(moments);
  return (
    <>
      {stale ? <p className="notice stale">{t("review.stale_evidence")}</p> : null}
      {moments.length === 0 ? (
        <p>{t("review.no_moments")}</p>
      ) : (
        <>
          <MatchSummary
            coached={coached}
            total={moments.length}
            locale={locale}
            matchIdentity={matchIdentity}
          />
          {coached.length ? (
            <section className="key-moments">
              <h2>{t("review.key_moments")}</h2>
              <ul className="moments">
                {coached.map(({ moment, index }) => (
                  <li key={index} id={momentAnchor(index)} className="moment-card">
                    <KeyMoment moment={moment} frameBase={frameBase} index={index} locale={locale} />
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
          <OtherMoments items={other} frameBase={frameBase} locale={locale} />
        </>
      )}
    </>
  );
}

function MatchReportResult({ report, frameBase, matchIdentity }) {
  const t = useT();
  const { locale } = useLocale();
  const display = matchReportDisplay(report, t);
  if (!display) {
    return <p className="note">{t("review.match_report_unavailable")}</p>;
  }
  const englishOriginal =
    locale !== "en" && display.proseShowsEnglishOriginal;
  const proseLang = englishOriginal ? "en" : undefined;
  return (
    <div className="match-report">
      {englishOriginal ? (
        <p className="note">{t("review.english_original")}</p>
      ) : null}
      {display.summary ? (
        <section className="match-summary">
          <h2>{t("review.match_heading")}</h2>
          <MatchIdentity identity={matchIdentity} />
          <p className="coaching-text" lang={proseLang}>
            {display.summary}
          </p>
        </section>
      ) : null}
      {display.keyMoments.length ? (
        <section className="key-moments">
          <h2>{t("review.key_moments")}</h2>
          <ul className="coaching-list" lang={proseLang}>
            {display.keyMoments.map((item, index) => (
              <li key={`key-${index}`}>
                <ReportItem item={item} />
                {item.clip || item.frame ? (
                  <MomentMedia moment={item} frameBase={frameBase} index={index} />
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {display.strengths.length ? (
        <section className="key-moments">
          <h2>{t("review.strengths")}</h2>
          <ul className="coaching-list" lang={proseLang}>
            {display.strengths.map((item, index) => (
              <li key={`strength-${index}`}>
                <ReportItem item={item} />
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {display.improvement ? (
        <section className="key-moments">
          <h2>{t("review.improvement_opportunity")}</h2>
          <div className="coaching" lang={proseLang}>
            <ReportItem item={display.improvement} />
          </div>
        </section>
      ) : null}
      {display.advice.length ? (
        <section className="match-summary next-match-practice">
          <h3>{t("review.next_match_advice")}</h3>
          <ul className="tips" lang={proseLang}>
            {display.advice.map((text, index) => (
              <li key={`advice-${index}`}>
                <span className="tip-text">{text}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {display.limitations.length ? (
        <section className="other-moments">
          <h2>{t("review.limitations_heading")}</h2>
          <ul>
            {display.limitations.map((text, index) => (
              <li key={`limit-${index}`}>{text}</li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

function ReportItem({ item }) {
  const t = useT();
  const roleKey =
    item.role === "observation"
      ? "review.role.observation"
      : item.role === "interpretation"
        ? "review.role.interpretation"
        : null;
  return (
    <>
      {roleKey ? <span className="note">{t(roleKey)} · </span> : null}
      <span className="coaching-text">{item.text}</span>
    </>
  );
}

function MatchSummary({ coached, total, locale, matchIdentity }) {
  const t = useT();
  const tips = nextGameTips(coached);
  return (
    <section className="match-summary">
      <h2>{t("review.match_heading")}</h2>
      <MatchIdentity identity={matchIdentity} />
      <p className="note">
        {coached.length
          ? t("review.match_counts", { count: coached.length, total })
          : t("review.no_key_moments")}
      </p>
      {tips.length ? <h3>{t("review.tips_heading")}</h3> : null}
      {tips.length === 1 ? (
        <div className="tips single">
          <Tip tip={tips[0]} locale={locale} />
        </div>
      ) : null}
      {tips.length > 1 ? (
        <ol className="tips">
          {tips.map((tip) => (
            <li key={tip.index}>
              <Tip tip={tip} locale={locale} />
            </li>
          ))}
        </ol>
      ) : null}
    </section>
  );
}

function MatchIdentity({ identity }) {
  if (!identity?.stage && !identity?.mode) {
    return null;
  }
  const label = [identity.stage, identity.mode].filter(Boolean).join(" · ");
  return (
    <div className="review-match-context" aria-label={label}>
      {identity.thumbnail ? (
        <img className="review-stage-thumbnail" src={identity.thumbnail} alt="" />
      ) : null}
      <div className="review-match-context-copy">
        {identity.stage ? <p className="review-match-stage">{identity.stage}</p> : null}
        {identity.mode ? <p className="review-match-mode">{identity.mode}</p> : null}
      </div>
    </div>
  );
}

function Tip({ tip, locale }) {
  const t = useT();
  const anchor = momentAnchor(tip.index);
  return (
    <>
      <span
        className="tip-text"
        lang={locale !== "en" && tip.moment.recommendations_locale === "en" ? "en" : undefined}
      >
        {tip.text}
      </span>
      <a
        className="tip-from"
        href={`#${anchor}`}
        onClick={(event) => {
          event.preventDefault();
          document.getElementById(anchor)?.scrollIntoView({ behavior: "smooth" });
        }}
      >
        {t("review.tip_from", { moment: momentTitle(tip.moment, t) })}
      </a>
    </>
  );
}

function KeyMoment({ moment, frameBase, index, locale }) {
  const t = useT();
  return (
    <>
      <h3>{momentTitle(moment, t)}</h3>
      <Coaching moment={moment} locale={locale} />
      {moment.clip || moment.frame ? <MomentMedia moment={moment} frameBase={frameBase} index={index} /> : null}
      <Evidence moment={moment} label={t("review.match_evidence")} />
      {moment.marks?.length ? (
        <AnalysisDetails>
          <EpisodeTimeline marks={moment.marks} gaps={moment.gaps || []} />
        </AnalysisDetails>
      ) : null}
    </>
  );
}

function Coaching({ moment, locale }) {
  const t = useT();
  const fellBack = locale !== "en" && moment.assessment_locale === "en";
  const recsFellBack = locale !== "en" && moment.recommendations_locale === "en";
  const recommendations = moment.recommendations;
  return (
    <div className="coaching">
      <h4>{t("review.work_on")}</h4>
      {recommendations.length === 1 ? (
        <p className="coaching-text" lang={recsFellBack ? "en" : undefined}>
          {recommendations[0]}
        </p>
      ) : (
        <ul className="coaching-list" lang={recsFellBack ? "en" : undefined}>
          {recommendations.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
      <h4 className="quiet-label">{t("review.coach_note")}</h4>
      <p className="coach-note" lang={fellBack ? "en" : undefined}>
        {moment.assessment}
      </p>
      {fellBack || recsFellBack ? <p className="note">{t("review.english_fallback")}</p> : null}
    </div>
  );
}

function Evidence({ moment, label }) {
  const lines = evidenceLines(moment);
  if (!lines.length) {
    return null;
  }
  return (
    <div className="evidence">
      <h4>{label}</h4>
      <ul>
        {lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </div>
  );
}

function AnalysisDetails({ children }) {
  const t = useT();
  return (
    <details className="analysis-details">
      <summary>{t("review.analysis_details")}</summary>
      {children}
    </details>
  );
}

function OtherMoments({ items, frameBase, locale }) {
  const t = useT();
  if (!items.length) {
    return null;
  }
  return (
    <section className="other-moments">
      <h2>{t("review.other_moments")}</h2>
      <p className="note">{t("review.other_intro")}</p>
      <ul className="moments">
        {items.map(({ moment, index }) => (
          <li key={index} id={momentAnchor(index)}>
            <OtherMoment moment={moment} frameBase={frameBase} index={index} locale={locale} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function OtherMoment({ moment, frameBase, index, locale }) {
  const t = useT();
  const marks = moment.marks || [];
  const observation = shownObservation(moment);
  return (
    <>
      <h3>{momentTitle(moment, t)}</h3>
      {observation ? (
        <>
          <h4 className="quiet-label">{t("review.what_happened")}</h4>
          <p
            className="coach-note"
            lang={locale !== "en" && moment.assessment_locale === "en" ? "en" : undefined}
          >
            {observation}
          </p>
        </>
      ) : null}
      {coachAttempted(moment) ? (
        <p className="no-recommendation">
          <strong>{t("review.no_recommendation")}</strong>
          <span>{t("review.no_recommendation_detail")}</span>
        </p>
      ) : null}
      <Evidence moment={moment} label={t("review.match_evidence")} />
      {moment.clip || moment.frame || marks.length ? (
        <AnalysisDetails>
          {moment.clip || moment.frame ? <MomentMedia moment={moment} frameBase={frameBase} index={index} /> : null}
          {marks.length ? <EpisodeTimeline marks={marks} gaps={moment.gaps || []} /> : null}
        </AnalysisDetails>
      ) : null}
    </>
  );
}

function momentTitle(moment, t) {
  if (moment.heading) {
    return moment.heading;
  }
  const time = t("review.video_time", { time: formatMatch(moment.video_time) });
  return `${scenarioTitle(moment.scenario_type, t)} — ${time}`;
}

function EpisodeTimeline({ marks, gaps }) {
  if (!marks.length) {
    return null;
  }
  const times = marks.map((mark) => Number(mark.video_time) || 0);
  const start = Math.min(...times);
  const span = Math.max(...times) - start;
  const spread = marks.length > 1 && span > 0;
  const lanes = markLanes(times, span, spread);
  const tall = lanes.some((lane) => lane > 0);
  return (
    <div className={timelineClass(spread, tall)}>
      {spread ? <div className="episode-track" /> : null}
      {marks.map((mark, index) => (
        <EpisodeMark
          key={`${mark.label}-${mark.video_time}-${index}`}
          mark={mark}
          spread={spread}
          lane={lanes[index]}
          left={spread ? ((times[index] - start) / span) * 100 : 0}
          align={markAlign(index, marks.length)}
          gap={index < marks.length - 1 ? gaps[index] : null}
          gapLeft={gapLeft(times, index, start, span, spread)}
        />
      ))}
    </div>
  );
}

function timelineClass(spread, tall) {
  if (!spread) {
    return "episode-row";
  }
  return tall ? "episode-timeline tall" : "episode-timeline";
}

function markLanes(times, span, spread) {
  const lanes = times.map(() => 0);
  if (!spread) {
    return lanes;
  }
  for (let index = 1; index < times.length; index += 1) {
    const gap = ((times[index] - times[index - 1]) / span) * 100;
    if (gap < 30) {
      lanes[index] = lanes[index - 1] === 0 ? 1 : 0;
    }
  }
  return lanes;
}

function EpisodeMark({ mark, spread, lane, left, align, gap, gapLeft }) {
  const t = useT();
  const place = spread ? { left: `${left}%` } : undefined;
  const remaining = mark.anchor ? formatRemaining(mark.seconds_remaining) : null;
  return (
    <>
      <div className={spread ? "episode-mark" : "episode-mark inline"} style={place}>
        <span className={mark.anchor ? "episode-dot anchor" : "episode-dot"} />
        <span
          className={copyClass(lane, mark.anchor)}
          style={spread ? { transform: align } : undefined}
        >
          <span className="episode-name">{mark.title}</span>
          {remaining ? (
            <span className="episode-clock">{t("review.remaining", { time: remaining })}</span>
          ) : null}
          {!mark.anchor && mark.offset_label ? (
            <span className="episode-clock">{mark.offset_label}</span>
          ) : null}
        </span>
      </div>
      {gap ? (
        <span
          className={spread ? "episode-gap" : "episode-gap-inline"}
          style={spread ? { left: `${gapLeft}%` } : undefined}
        >
          {gap}
        </span>
      ) : null}
    </>
  );
}

function copyClass(lane, anchor) {
  const names = ["episode-copy"];
  if (lane) {
    names.push("low");
  }
  if (anchor) {
    names.push("anchor");
  }
  return names.join(" ");
}

function gapLeft(times, index, start, span, spread) {
  if (!spread || index >= times.length - 1) {
    return 0;
  }
  return (((times[index] + times[index + 1]) / 2 - start) / span) * 100;
}

function markAlign(index, count) {
  if (index === 0) {
    return "translateX(0)";
  }
  if (index === count - 1) {
    return "translateX(-100%)";
  }
  return "translateX(-50%)";
}

function scenarioTitle(type, t) {
  if (!type) {
    return t("review.moment");
  }
  const key = `scenario.${type}`;
  const label = t(key);
  return label === key ? titleCase(type) : label;
}

function MomentMedia({ moment, frameBase, index }) {
  const [state, setState] = useState({ retryCount: 0, failed: false });
  useEffect(() => {
    setState({ retryCount: 0, failed: false });
  }, [frameBase, index]);
  if (!moment.clip || state.failed) {
    return moment.frame ? <MomentStill frameBase={frameBase} index={index} /> : null;
  }
  return (
    <video
      key={state.retryCount}
      className="still"
      controls
      playsInline
      preload="none"
      poster={
        moment.frame
          ? mediaResourceUrl(frameBase, index, "frame", state.retryCount)
          : undefined
      }
      src={mediaResourceUrl(frameBase, index, "clip", state.retryCount)}
      onError={() => setState((current) => nextMediaErrorState(current))}
    />
  );
}

function MomentStill({ frameBase, index }) {
  const [state, setState] = useState({ retryCount: 0, failed: false });
  useEffect(() => {
    setState({ retryCount: 0, failed: false });
  }, [frameBase, index]);
  if (state.failed) {
    return null;
  }
  return (
    <img
      key={state.retryCount}
      className="still"
      alt=""
      loading="lazy"
      src={mediaResourceUrl(frameBase, index, "frame", state.retryCount)}
      onError={() => setState((current) => nextMediaErrorState(current))}
    />
  );
}

function copyWithSelection(link) {
  const area = document.createElement("textarea");
  area.value = link;
  area.setAttribute("readonly", "");
  document.body.appendChild(area);
  area.select();
  const copiedLink = document.execCommand("copy");
  area.remove();
  return copiedLink;
}

function titleCase(value) {
  return String(value || "Moment")
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}
