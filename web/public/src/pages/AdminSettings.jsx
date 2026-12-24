import { useEffect, useState } from "react";
import {
  loadAdminPrice,
  loadAdminWorkerCapacity,
  saveAdminPrice,
  saveAdminUploadLimits,
  saveAdminWorkerCapacity,
} from "../api.js";
import { limitChanges, limitInputs, limitSourceLabel, mergeLimits, UPLOAD_LIMITS } from "./adminLimits.js";
import { centsFromDollars, formatUsd } from "./submitForm.js";
import { AdminError, AdminLoading } from "./AdminUi.jsx";

export function AdminSettingsPage() {
  const [price, setPrice] = useState(null);
  const [worker, setWorker] = useState(null);
  const [dollars, setDollars] = useState("");
  const [limitDraft, setLimitDraft] = useState(null);
  const [environmentDefaults, setEnvironmentDefaults] = useState({});
  const [workerValue, setWorkerValue] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let stopped = false;
    Promise.all([loadAdminPrice(), loadAdminWorkerCapacity()])
      .then(([nextPrice, nextWorker]) => {
        if (stopped) return;
        setPrice(nextPrice);
        setDollars(nextPrice.price_cents == null ? "" : (nextPrice.price_cents / 100).toFixed(2));
        setLimitDraft(limitInputs(nextPrice));
        setEnvironmentDefaults(defaultDraft(nextPrice));
        setWorker(nextWorker);
        setWorkerValue(String(nextWorker.max_concurrent_jobs));
      })
      .catch((exc) => {
        if (!stopped) setError(exc.message);
      })
      .finally(() => {
        if (!stopped) setLoading(false);
      });
    return () => {
      stopped = true;
    };
  }, []);

  async function onSubmit(event) {
    event.preventDefault();
    setError("");
    setSaved("");
    if (!price || !worker || !limitDraft) return;

    const currentDollars = price.price_cents == null ? "" : (price.price_cents / 100).toFixed(2);
    const priceUntouched = dollars.trim() === currentDollars;
    const nextCents = priceUntouched ? price.price_cents : centsFromDollars(dollars);
    if (!priceUntouched && nextCents == null) {
      setError("Enter a dollar amount with at most two decimal places.");
      return;
    }

    const limitValidationInputs = { ...limitDraft };
    for (const { key, resettable } of UPLOAD_LIMITS) {
      if (resettable && environmentDefaults[key]) {
        limitValidationInputs[key] = String(price[key] ?? "");
      }
    }
    const limitResult = limitChanges(price, limitValidationInputs);
    if (limitResult.error && limitResult.error !== "Nothing changed.") {
      setError(limitResult.error);
      return;
    }
    const uploadChanges = { ...(limitResult.changes || {}) };
    for (const { key, resettable } of UPLOAD_LIMITS) {
      if (resettable && environmentDefaults[key] && price[`${key}_source`] === "saved") {
        uploadChanges[key] = null;
      }
    }

    const workerText = workerValue.trim();
    const workerChanged = workerText !== String(worker.max_concurrent_jobs);
    const nextWorkerCount = Number(workerText);
    if (
      workerChanged
      && (!Number.isInteger(nextWorkerCount) || nextWorkerCount < worker.min || nextWorkerCount > worker.max)
    ) {
      setError(`Enter a whole number from ${worker.min} to ${worker.max}.`);
      return;
    }

    const priceChanged = !priceUntouched && nextCents !== price.price_cents;
    const limitsChanged = Object.keys(uploadChanges).length > 0;
    if (!priceChanged && !limitsChanged && !workerChanged) {
      setSaved("No changes to save.");
      return;
    }

    const completed = [];
    setSaving(true);
    try {
      if (priceChanged) {
        const next = await saveAdminPrice(nextCents);
        setPrice((current) => ({ ...current, ...next }));
        setDollars(next.price_cents == null ? "" : (next.price_cents / 100).toFixed(2));
        completed.push("Price");
      }
      if (limitsChanged) {
        const next = await saveAdminUploadLimits(uploadChanges);
        setPrice((current) => mergeLimits(current, next));
        setLimitDraft(limitInputs(next));
        setEnvironmentDefaults(defaultDraft(next));
        completed.push("Upload limits");
      }
      if (workerChanged) {
        const next = await saveAdminWorkerCapacity(nextWorkerCount);
        setWorker(next);
        setWorkerValue(String(next.max_concurrent_jobs));
        completed.push("Worker capacity");
      }
      setSaved("Settings saved.");
    } catch (exc) {
      setError(
        completed.length
          ? `${exc.message} Saved before the error: ${completed.join(", ")}.`
          : exc.message,
      );
    } finally {
      setSaving(false);
    }
  }

  function edit(setter, value) {
    setter(value);
    setError("");
    setSaved("");
  }

  return (
    <section className="admin-settings-page">
      <header className="admin-settings-heading">
        <div>
          <h1>Settings</h1>
          <p>Manage pricing, upload limits, and worker capacity.</p>
        </div>
      </header>
      <AdminError message={error} />
      {loading ? <AdminLoading /> : null}
      {!loading && price && worker && limitDraft ? (
        <form className="admin-settings-form" onSubmit={onSubmit}>
          <fieldset disabled={saving}>
            <div className="admin-settings-primary-grid">
              <section className="admin-settings-card" aria-labelledby="settings-price-heading">
                <h2 id="settings-price-heading">Pricing</h2>
                <p className="admin-settings-card-note">
                  Current analysis price: {price.price_cents == null ? "Unavailable" : formatUsd(price.price_cents)}.
                </p>
                <label>
                  Price per analysis (USD)
                  <input
                    value={dollars}
                    inputMode="decimal"
                    placeholder="0.00"
                    onChange={(event) => edit(setDollars, event.target.value)}
                  />
                </label>
              </section>

              <section className="admin-settings-card" aria-labelledby="settings-worker-heading">
                <h2 id="settings-worker-heading">Worker capacity</h2>
                <p className="admin-settings-card-note">
                  {worker.active_jobs} running on worker {worker.worker_key} · allowed range {worker.min}–{worker.max}.
                </p>
                <label>
                  Videos this worker analyzes at once
                  <input
                    value={workerValue}
                    type="number"
                    min={worker.min}
                    max={worker.max}
                    step={1}
                    inputMode="numeric"
                    onChange={(event) => edit(setWorkerValue, event.target.value)}
                  />
                </label>
                <p className="admin-settings-help">
                  This controls this analysis worker, not the site-wide upload limit. Lowering it lets current jobs
                  finish and pauses new jobs until capacity is available.
                </p>
              </section>
            </div>

            <section className="admin-settings-card admin-upload-limits" aria-labelledby="settings-limits-heading">
              <div className="admin-settings-section-heading">
                <div>
                  <h2 id="settings-limits-heading">Upload limits</h2>
                  <p className="admin-settings-card-note">
                    Accepting a submission uses an hourly slot, even if the proxy later rejects its video. The network
                    limit applies across guests and logged-in users.
                  </p>
                </div>
              </div>
              <div className="admin-upload-limit-grid">
                {UPLOAD_LIMITS.map(({ key, label, resettable }) => {
                  const usingDefault = resettable && Boolean(environmentDefaults[key]);
                  const currentSource = limitSourceLabel(price, key);
                  const sourceLabel = usingDefault ? "Environment default" : currentSource;
                  return (
                    <div className="admin-upload-limit" key={key}>
                      <label>
                        {label}
                        <span className="admin-setting-source">{sourceLabel}</span>
                        <input
                          value={limitDraft[key]}
                          type="number"
                          min={1}
                          max={100}
                          step={1}
                          inputMode="numeric"
                          disabled={usingDefault}
                          onChange={(event) => {
                            setLimitDraft((current) => ({ ...current, [key]: event.target.value }));
                            if (resettable) {
                              setEnvironmentDefaults((current) => ({ ...current, [key]: false }));
                            }
                            setError("");
                            setSaved("");
                          }}
                        />
                      </label>
                      {resettable ? (
                        <label className="admin-use-default">
                          <input
                            type="checkbox"
                            checked={usingDefault}
                            onChange={(event) => {
                              setEnvironmentDefaults((current) => ({ ...current, [key]: event.target.checked }));
                              setError("");
                              setSaved("");
                            }}
                          />
                          Use environment default
                          {usingDefault && currentSource === "saved" ? <span>(pending save)</span> : null}
                        </label>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </section>
          </fieldset>
          <div className="admin-settings-actions">
            {saved ? <p className="admin-settings-saved" role="status">{saved}</p> : null}
            <button className="admin-settings-save" type="submit" disabled={saving}>
              {saving ? "Saving settings…" : "Save settings"}
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}

function defaultDraft(price) {
  return Object.fromEntries(
    UPLOAD_LIMITS.filter(({ resettable }) => resettable)
      .map(({ key }) => [key, price?.[`${key}_source`] !== "saved"]),
  );
}
