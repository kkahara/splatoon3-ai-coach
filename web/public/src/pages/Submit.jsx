import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AccountBar } from "../AccountBar.jsx";
import { LocaleLink } from "../LocaleLink.jsx";
import {
  createSubmission,
  loadAccount,
  loadConfig,
  markUploaded,
  openCheckout,
  recordPageView,
  uploadVideo,
  validateVoucher,
} from "../api.js";
import { ReviewCodeForm } from "./ReviewCodeForm.jsx";
import { useVoucher, VoucherField } from "./VoucherField.jsx";
import heroBannerEn from "../assets/splatoon3-ai-coach-banner-en.jpg";
import heroBannerFr from "../assets/splatoon3-ai-coach-banner-fr.jpg";
import heroBannerJa from "../assets/splatoon3-ai-coach-banner-ja.jpg";
import reviewSampleEnglish from "../assets/review-samples/english.png";
import reviewSampleEnglishThumb from "../assets/review-samples/english-thumb.jpg";
import reviewSampleFrench from "../assets/review-samples/french.png";
import reviewSampleFrenchThumb from "../assets/review-samples/french-thumb.jpg";
import reviewSampleJapanese from "../assets/review-samples/japanese.png";
import reviewSampleJapaneseThumb from "../assets/review-samples/japanese-thumb.jpg";
import reviewSampleSpanish from "../assets/review-samples/spanish.png";
import reviewSampleSpanishThumb from "../assets/review-samples/spanish-thumb.jpg";
import { useLocale, useT } from "../i18n/LocaleContext.jsx";
import { withLocale } from "../i18n/paths.js";
import {
  formatFileSize,
  submissionBody,
  submitButtonLabel,
  submitError,
  submitReady,
  videoProblem,
  voucherErrorKey,
} from "./submitForm.js";

const REGULAR_MAX_BYTES = 750 * 1024 * 1024;

const REVIEW_SAMPLES = [
  {
    locale: "ja",
    thumbnail: reviewSampleJapaneseThumb,
    image: reviewSampleJapanese,
  },
  {
    locale: "en",
    thumbnail: reviewSampleEnglishThumb,
    image: reviewSampleEnglish,
  },
  {
    locale: "es",
    thumbnail: reviewSampleSpanishThumb,
    image: reviewSampleSpanish,
  },
  {
    locale: "fr",
    thumbnail: reviewSampleFrenchThumb,
    image: reviewSampleFrench,
  },
];

// No separate ES asset yet — French banner covers both fr and es.
const HERO_BANNERS = {
  en: heroBannerEn,
  ja: heroBannerJa,
  fr: heroBannerFr,
  es: heroBannerFr,
};

function heroBannerFor(locale) {
  return HERO_BANNERS[locale] ?? HERO_BANNERS.en;
}

function videoLimits(config, t) {
  if (config && config.max_video_bytes == null) {
    return t("submit.drop_limits_any");
  }
  const bytes = config?.max_video_bytes || REGULAR_MAX_BYTES;
  const mb = Math.round(bytes / (1024 * 1024));
  return t("submit.drop_limits", { mb });
}

/** Size cap to enforce, or null when there is none or config has not loaded. */
function videoCap(config) {
  return config?.max_video_bytes ?? null;
}

function SampleReview() {
  const t = useT();
  const { locale } = useLocale();
  const [activeSample, setActiveSample] = useState(null);
  const dialogRef = useRef(null);
  const sample = REVIEW_SAMPLES.find((entry) => entry.locale === locale) || REVIEW_SAMPLES[0];

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!activeSample || !dialog) return undefined;
    dialog.showModal();
    return () => {
      if (dialog.open) dialog.close();
    };
  }, [activeSample]);

  return (
    <section className="sample-card" aria-labelledby="sample-heading">
      <header>
        <h2 id="sample-heading">{t("sample.heading")}</h2>
        <span className="sample-tag">{t("sample.tag")}</span>
      </header>
      <dl>
        <dt>{t("sample.improve_label")}</dt>
        <dd>{t("sample.improve")}</dd>
        <dt>{t("sample.next_label")}</dt>
        <dd>
          {t("sample.next")}
          <div className="sample-review-gallery" role="group" aria-label={t("sample.gallery_label")}>
            <p className="sample-review-hint">{t("sample.click_to_enlarge")}</p>
            <button
              type="button"
              className="sample-review-thumbnail"
              aria-label={t("sample.open_image")}
              onClick={() => setActiveSample(sample)}
            >
              <img src={sample.thumbnail} alt="" loading="lazy" />
            </button>
          </div>
        </dd>
      </dl>
      {activeSample ? (
        <dialog
          ref={dialogRef}
          className="sample-review-lightbox"
          aria-labelledby="sample-review-lightbox-title"
          onClose={() => setActiveSample(null)}
          onClick={(event) => {
            if (event.target === dialogRef.current) dialogRef.current.close();
          }}
        >
          <header>
            <h2 id="sample-review-lightbox-title">
              {t("sample.preview_heading")}
            </h2>
            <button
              type="button"
              className="sample-review-close"
              aria-label={t("sample.close_image")}
              onClick={() => dialogRef.current?.close()}
            >
              ×
            </button>
          </header>
          <img
            className="sample-review-full-image"
            src={activeSample.image}
            alt={t("sample.image_alt")}
          />
        </dialog>
      ) : null}
    </section>
  );
}

function ChosenVideo({ file, onClear }) {
  const t = useT();
  const [duration, setDuration] = useState(0);
  const [preview, setPreview] = useState("");
  useEffect(() => {
    setDuration(0);
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return (
    <div className="file-chosen" role="group" aria-label={t("submit.chosen_file")}>
      <video className="file-preview" src={preview} muted playsInline preload="metadata" onLoadedMetadata={(event) => setDuration(event.currentTarget.duration)} />
      <span className="file-meta">
        <span className="file-name">{file.name}</span>
        <span className="file-size">{formatFileSize(file.size)}{duration ? ` · ${Math.floor(duration / 60)}:${String(Math.floor(duration % 60)).padStart(2, "0")}` : ""}</span>
      </span>
      <button type="button" className="file-cancel" onClick={onClear}>
        {t("submit.cancel_file")}
      </button>
    </div>
  );
}

function DropZone({ inputRef, limits, onChoose }) {
  const t = useT();
  const [dragging, setDragging] = useState(false);
  return (
    <>
      <input
        id="video-input"
        ref={inputRef}
        className="drop-input"
        type="file"
        accept=".mp4,.mov,video/mp4,video/quicktime"
        onChange={(event) => onChoose(event.target.files?.[0] || null)}
      />
      <label
        htmlFor="video-input"
        className={dragging ? "dropzone dragging" : "dropzone"}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          onChoose(event.dataTransfer.files?.[0] || null);
        }}
      >
        <span className="drop-title">{t("submit.drop_title")}</span>
        <span className="drop-limits">{limits}</span>
        <span className="drop-hint">{t("submit.drop_hint")}</span>
      </label>
    </>
  );
}

function UploadFacts({ config }) {
  const t = useT();
  return (
    <ul className="upload-facts">
      <li>{t("submit.duration")}</li>
      {config?.retention_days ? (
        <li>{t("submit.retention", { days: config.retention_days })}</li>
      ) : null}
    </ul>
  );
}

const METHODS = [
  ["video", "review_code.upload_method"],
  ["review_code", "review_code.code_method"],
];

function MethodTabs({ method, onChange }) {
  const t = useT();
  function onKeyDown(event) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!step) {
      return;
    }
    const index = METHODS.findIndex(([id]) => id === method);
    const [next] = METHODS[(index + step + METHODS.length) % METHODS.length];
    onChange(next);
    document.getElementById(`method-tab-${next}`)?.focus();
  }
  return (
    <div className="method-tabs" role="tablist" aria-label={t("review_code.method")}>
      {METHODS.map(([id, label]) => (
        <button
          key={id}
          id={`method-tab-${id}`}
          className="method-tab"
          type="button"
          role="tab"
          aria-selected={method === id}
          aria-controls={`method-panel-${id}`}
          tabIndex={method === id ? 0 : -1}
          onClick={() => onChange(id)}
          onKeyDown={onKeyDown}
        >
          {t(label)}
        </button>
      ))}
    </div>
  );
}

export function SubmitPage() {
  const navigate = useNavigate();
  const { locale } = useLocale();
  const t = useT();
  const [config, setConfig] = useState(null);
  const [file, setFile] = useState(null);
  const [method, setMethod] = useState("video");
  const fileInput = useRef(null);
  const turnstileGeneration = useRef(0);
  const [account, setAccount] = useState(null);
  const [notify, setNotify] = useState(false);
  const [notifyTouched, setNotifyTouched] = useState(false);
  const [email, setEmail] = useState("");
  const [turnstileToken, setTurnstileToken] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(null);
  const voucher = useVoucher(validateVoucher);

  const sessionKey = account ? `${account.role}:${account.email}` : "";

  useEffect(() => {
    recordPageView().catch(() => {});
    loadAccount()
      .then(setAccount)
      .catch((exc) => setError(exc.message));
  }, []);

  useEffect(() => {
    // The priced label depends on the session: an admin is not charged.
    let current = true;
    loadConfig()
      .then((next) => {
        if (current) {
          setConfig(next);
        }
      })
      .catch((exc) => {
        if (current) {
          setError(exc.message);
        }
      });
    return () => {
      current = false;
    };
  }, [sessionKey]);

  useEffect(() => {
    if (account && !notifyTouched) {
      setNotify(Boolean(account.notify_by_email));
    }
  }, [account, notifyTouched]);

  useEffect(() => {
    if (!config?.turnstile_site_key) {
      return undefined;
    }
    setTurnstileToken("");
    const generation = ++turnstileGeneration.current;
    const script = document.createElement("script");
    script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js";
    script.async = true;
    script.onload = () => {
      if (generation !== turnstileGeneration.current) return;
      const slot = document.getElementById("turnstile-slot");
      if (slot && window.turnstile) {
        window.turnstile.render(slot, {
          sitekey: config.turnstile_site_key,
          callback: (token) => setTurnstileToken(token),
        });
      }
    };
    document.body.appendChild(script);
    return () => {
      turnstileGeneration.current += 1;
      script.remove();
      const slot = document.getElementById("turnstile-slot");
      if (slot) slot.replaceChildren();
    };
  }, [config?.turnstile_site_key, method]);

  function clearFile() {
    setFile(null);
    setError("");
    if (fileInput.current) {
      fileInput.current.value = "";
    }
  }

  function chooseFile(next) {
    if (!next) {
      return;
    }
    const problem = videoProblem(next, videoCap(config));
    if (problem) {
      clearFile();
      setError(t(problem));
      return;
    }
    setFile(next);
    setError("");
  }

  async function onSubmit(event) {
    event.preventDefault();
    setError("");
    let cfg = config;
    if (!cfg) {
      try {
        cfg = await loadConfig();
        setConfig(cfg);
      } catch (exc) {
        setError(exc.message);
        return;
      }
    }
    const token = cfg.dev_mode ? "dev" : turnstileToken;
    const maxBytes = cfg.max_video_bytes == null ? null : cfg.max_video_bytes;
    const problem = submitError({ file, maxBytes, token });
    if (problem) {
      setError(t(problem));
      return;
    }
    const fresh = await loadConfig();
    if (fresh.payment_required && fresh.price_cents !== config?.price_cents) {
      setConfig(fresh);
      setError(t("submit.price_changed"));
      return;
    }
    setBusy(true);
    setUploadProgress(null);
    try {
      const created = await createSubmission(
        submissionBody({ token, file, account, notify, email, voucherCode: voucher.code }),
      );
      setUploadProgress(0);
      await uploadVideo(created.upload, file, setUploadProgress);
      setUploadProgress(100);
      await markUploaded(created.token);
      if (created.voucher_state === "pending") {
        navigate(withLocale(locale, created.review_path));
        return;
      }
      if (created.payment_required) {
        const checkout = await openCheckout(created.token);
        if (checkout.url) {
          window.location.assign(checkout.url);
          return;
        }
      }
      navigate(withLocale(locale, created.review_path));
    } catch (exc) {
      const key = voucherErrorKey(exc.reason);
      setError(key ? t(key) : exc.message);
      setBusy(false);
    }
  }

  return (
    <main className="sheet landing-page">
      <AccountBar account={account} onChange={setAccount} />
      <div className="hero">
        <img className="hero-banner" src={heroBannerFor(locale)} alt="" />
        <div className="hero-copy">
          <h1>{t("submit.title")}</h1>
          <p className="hero-lede">{t("submit.intro")}</p>
          <a className="hero-action" href="#upload-heading">
            {t("submit.hero_action")} <span aria-hidden="true">↓</span>
          </a>
        </div>
      </div>
      <div className="submit-layout">
        <div className="submit-primary">
          {config?.review_codes_enabled ? (
            <>
              <MethodTabs method={method} onChange={setMethod} />
              {method === "review_code" ? (
                <ReviewCodeForm
                  account={account}
                  config={config}
                  turnstileToken={turnstileToken}
                  showTurnstile={Boolean(config?.turnstile_site_key)}
                />
              ) : null}
            </>
          ) : null}
          <section
            hidden={method !== "video"}
            className="upload-card"
            aria-labelledby="upload-heading"
            {...(config?.review_codes_enabled
              ? { id: "method-panel-video", role: "tabpanel" }
              : {})}
          >
            <div className="upload-heading-row">
              <div>
                <p className="eyebrow">{t("submit.flow.upload")}</p>
                <h2 id="upload-heading">{t("submit.upload_heading")}</h2>
              </div>
            </div>
            <form onSubmit={onSubmit}>
              {file ? (
                <ChosenVideo file={file} onClear={clearFile} />
              ) : (
                <DropZone inputRef={fileInput} limits={videoLimits(config, t)} onChoose={chooseFile} />
              )}
              {busy ? (
                <div className="upload-progress" role="status">
                  <div className="upload-progress-copy">
                    <strong>{uploadProgress === null ? t("submit.progress_prepare") : t("submit.progress_upload")}</strong>
                    {uploadProgress !== null ? <span>{uploadProgress}%</span> : null}
                  </div>
                  {uploadProgress !== null ? (
                    <progress max="100" value={uploadProgress} aria-label={t("submit.progress_upload")} />
                  ) : <div className="upload-progress-indeterminate" aria-hidden="true" />}
                </div>
              ) : null}
              <label className="check">
                <input
                  type="checkbox"
                  checked={notify}
                  onChange={(event) => {
                    setNotifyTouched(true);
                    setNotify(event.target.checked);
                  }}
                />
                {t("submit.notify")}
              </label>
              {!account && notify ? (
                <label>
                  {t("common.email")}
                  <input
                    type="email"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    required
                  />
                </label>
              ) : null}
              {config?.turnstile_site_key && (!config?.review_codes_enabled || method === "video") ? (
                <div className="turnstile-panel"><div id="turnstile-slot" /></div>
              ) : null}
              {error ? <p className="error">{error}</p> : null}
              {config?.payment_required && config.price_cents > 0 ? (
                <>
                  <p className="note">{t("submit.one_time")}</p>
                  <p className="note">{t("submit.terms")}</p>
                </>
              ) : null}
              <VoucherField voucher={voucher} disabled={busy} />
              <button
                type="submit"
                disabled={
                  busy
                  || !config
                  || voucher.checking
                  || (config?.payment_required && config.price_cents == null)
                  || !submitReady({ file })
                }
              >
                {busy
                  ? t("submit.submitting")
                  : submitButtonLabel(t, config, { accepted: voucher.accepted })}
              </button>
              <UploadFacts config={config} />
            </form>
          </section>
        </div>
        <aside className="submit-aside">
          <SampleReview />
          <section className="steps-card" aria-label={t("submit.flow_label")}>
            <p className="eyebrow">{t("submit.flow_label")}</p>
            <ol>
              {[
                method === "review_code" ? t("submit.flow.review_code") : t("submit.flow.upload"),
                t("submit.flow.analyze"),
                t("submit.flow.review"),
              ].map((step, index) => (
                <li key={`${index}-${step}`}>
                  <div className="steps-card-row">
                    <span className="steps-card-number">{index + 1}.</span>
                    <span className="steps-card-copy">{step}</span>
                  </div>
                  {index < 2 ? (
                    <span className="steps-card-connector" aria-hidden="true">
                      <b>↓</b>
                    </span>
                  ) : null}
                </li>
              ))}
            </ol>
          </section>
        </aside>
      </div>
      <section className="account-history-cta" aria-labelledby="account-history-title">
        <h2 id="account-history-title">
          <svg viewBox="0 0 32 32" aria-hidden="true">
            <path d="M6.2 11.4A12 12 0 1 1 4.5 17" />
            <path d="M3.5 7.5v6.4h6.4M16 9.5v7l4.7 2.7" />
          </svg>
          {t("landing.history_title")}
        </h2>
        <p>{t("landing.history_body")}</p>
        <LocaleLink className="account-history-cta-link" to="/register">
          {t("landing.history_cta")}
        </LocaleLink>
      </section>
    </main>
  );
}
