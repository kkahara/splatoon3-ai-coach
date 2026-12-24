import { useEffect, useState } from "react";
import { loadAdminLlm } from "../api.js";
import { formatEstimatedCost, formatRate } from "./adminFormat.js";
import { WindowSelect } from "./AdminCoaching.jsx";
import { AdminError, AdminLoading } from "./AdminUi.jsx";

export function AdminLlmPage() {
  const [windowName, setWindowName] = useState("24h");
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stopped = false;
    setReport(null);
    setError("");
    loadAdminLlm({ window: windowName })
      .then((next) => {
        if (!stopped) {
          setReport(next);
        }
      })
      .catch((exc) => {
        if (!stopped) {
          setError(exc.message);
        }
      });
    return () => {
      stopped = true;
    };
  }, [windowName]);

  return (
    <section className="llm-page">
      <header className="llm-page-heading">
        <div>
          <h1>LLM Monitoring</h1>
          <p>AI provider performance and usage</p>
        </div>
        <div className="llm-page-controls">
          {report ? <HealthStatus report={report} /> : null}
          <WindowSelect value={windowName} onChange={setWindowName} />
        </div>
      </header>
      <AdminError message={error} />
      {!report && !error ? <AdminLoading /> : null}
      {report ? <LlmReport report={report} /> : null}
    </section>
  );
}

function HealthStatus({ report }) {
  const requested = number(report.requested);
  const failed = number(report.failed);
  const label = requested === 0 ? "No requests" : failed === 0 ? "Operational" : "Degraded";
  const state = requested === 0 ? "idle" : failed === 0 ? "healthy" : "degraded";
  return <span className={`llm-health llm-health-${state}`}>{label}</span>;
}

function LlmReport({ report }) {
  const calls = number(report.calls);
  const requested = number(report.requested);
  const succeeded = number(report.succeeded);
  const failed = number(report.failed);
  const skipped = number(report.skipped);
  const latency = report.latency_ms || {};
  const inputTokens = number(report.input_tokens_est);
  const outputTokens = number(report.output_tokens_est);
  const totalTokens = inputTokens + outputTokens;
  const successRate = requested > 0 ? succeeded / requested : null;

  return (
    <div className="llm-dashboard">
      <section className="llm-section" aria-labelledby="llm-key-metrics">
        <h2 id="llm-key-metrics">Key metrics</h2>
        <div className="llm-kpi-grid">
          <MetricCard
            label="Total calls"
            value={formatCount(calls)}
            detail={`${formatCount(requested)} requested · ${formatCount(skipped)} skipped`}
          />
          <MetricCard
            label="Success rate"
            value={formatRate(successRate)}
            detail={`${formatCount(succeeded)} of ${formatCount(requested)} requested`}
            tone={requested > 0 && failed === 0 ? "positive" : ""}
          />
          <MetricCard
            label="Median latency"
            value={formatLatency(latency.median)}
            detail={`${formatCount(latency.n)} timed calls`}
          />
          <MetricCard
            label="Total tokens"
            value={formatCompactCount(totalTokens)}
            detail={`${formatCount(inputTokens)} input · ${formatCount(outputTokens)} output`}
          />
        </div>
      </section>

      <section className="llm-section" aria-labelledby="llm-activity-heading">
        <div className="llm-section-heading">
          <div>
            <h2 id="llm-activity-heading">Activity over time</h2>
            <p>Calls by status in the selected window. Skipped calls are not provider requests.</p>
          </div>
        </div>
        <ActivityChart series={report.series} windowName={report.window} />
      </section>

      <section className="llm-section" aria-labelledby="llm-call-status">
        <h2 id="llm-call-status">Call status</h2>
        <StatusBreakdown calls={calls} succeeded={succeeded} skipped={skipped} failed={failed} />
      </section>

      <div className="llm-detail-grid">
        <LatencyPanel latency={latency} />
        <UsagePanel report={report} inputTokens={inputTokens} outputTokens={outputTokens} totalTokens={totalTokens} />
      </div>

      <ProviderModelTable rows={report.models} />
    </div>
  );
}

function MetricCard({ label, value, detail, tone = "" }) {
  return (
    <dl className={`admin-card llm-kpi ${tone ? `llm-kpi-${tone}` : ""}`}>
      <dt>{label}</dt>
      <dd>{value}</dd>
      <div className="llm-kpi-detail">{detail}</div>
    </dl>
  );
}

function StatusBreakdown({ calls, succeeded, skipped, failed }) {
  const statuses = [
    { key: "succeeded", label: "Succeeded", count: succeeded },
    { key: "skipped", label: "Skipped", count: skipped },
    { key: "failed", label: "Failed", count: failed },
  ];
  return (
    <div className="llm-status-list">
      {statuses.map((item) => {
        const share = calls > 0 ? (item.count / calls) * 100 : 0;
        return (
          <div className="llm-status-row" key={item.key}>
            <div className="llm-status-label">
              <span>{item.label}</span>
              <strong>{formatCount(item.count)}</strong>
            </div>
            <div className="llm-status-track" aria-hidden="true">
              <span className={`llm-status-fill llm-status-${item.key}`} style={{ width: `${share}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ActivityChart({ series, windowName }) {
  const points = Array.isArray(series)
    ? series.map((row) => {
        const calls = number(row.calls);
        const succeeded = number(row.succeeded);
        const failed = number(row.failed);
        return {
          bucket: row.bucket,
          calls,
          succeeded,
          failed,
          skipped: Math.max(0, calls - succeeded - failed),
        };
      })
    : [];
  if (points.length === 0) {
    return <p className="llm-empty">Activity timeline is unavailable for this window.</p>;
  }
  const peak = Math.max(1, ...points.map((point) => point.calls));
  if (peak === 1 && points.every((point) => point.calls === 0)) {
    return <p className="llm-empty">No calls were recorded in this window.</p>;
  }
  const tickIndices = [...new Set([0, 0.25, 0.5, 0.75, 1].map((position) =>
    Math.round(position * (points.length - 1)),
  ))];

  return (
    <>
      <div
        className="llm-activity-chart"
        role="img"
        aria-label="Stacked calls by time interval"
        style={{ "--llm-point-count": points.length }}
      >
        {points.map((point, index) => {
          const height = point.calls > 0 ? Math.max(3, (point.calls / peak) * 100) : 0;
          const title = `${formatBucket(point.bucket, windowName)}: ${formatCount(point.calls)} calls; ${formatCount(point.succeeded)} succeeded, ${formatCount(point.failed)} failed, ${formatCount(point.skipped)} skipped`;
          return (
            <div className="llm-activity-cell" key={`${point.bucket || "bucket"}-${index}`} title={title}>
              <div className="llm-activity-column" style={{ height: `${height}%` }}>
                {point.succeeded ? <span className="llm-activity-succeeded" style={{ flexGrow: point.succeeded }} /> : null}
                {point.failed ? <span className="llm-activity-failed" style={{ flexGrow: point.failed }} /> : null}
                {point.skipped ? <span className="llm-activity-skipped" style={{ flexGrow: point.skipped }} /> : null}
              </div>
            </div>
          );
        })}
      </div>
      <div className="llm-activity-axis" aria-hidden="true">
        {tickIndices.map((index) => <span key={index}>{formatBucket(points[index].bucket, windowName)}</span>)}
      </div>
      <div className="llm-legend" aria-label="Activity chart legend">
        <LegendItem tone="succeeded" label="Succeeded" />
        <LegendItem tone="failed" label="Failed" />
        <LegendItem tone="skipped" label="Skipped" />
      </div>
    </>
  );
}

function LegendItem({ tone, label }) {
  return <span className="llm-legend-item"><i className={`llm-legend-swatch llm-legend-${tone}`} />{label}</span>;
}

function LatencyPanel({ latency }) {
  const measurements = [
    { label: "Median", value: latency.median },
    { label: "p95", value: latency.p95 },
  ];
  const available = measurements
    .filter((item) => item.value != null && item.value !== "")
    .map((item) => Number(item.value))
    .filter(Number.isFinite);
  const maximum = Math.max(0, ...available);
  return (
    <section className="llm-panel" aria-labelledby="llm-latency-heading">
      <h2 id="llm-latency-heading">Latency</h2>
      <p className="llm-panel-note">Median and p95 across {formatCount(latency.n)} timed calls.</p>
      {available.length ? (
        <div className="llm-latency-list">
          {measurements.map((item) => {
            const value = Number(item.value);
            const width = Number.isFinite(value) && maximum > 0 ? Math.max(3, (value / maximum) * 100) : 0;
            return (
              <div className="llm-latency-row" key={item.label}>
                <div className="llm-latency-label"><span>{item.label}</span><strong>{formatLatency(item.value)}</strong></div>
                <div className="llm-latency-track"><span style={{ width: `${width}%` }} /></div>
              </div>
            );
          })}
        </div>
      ) : <p className="llm-empty">No timed calls in this window.</p>}
    </section>
  );
}

function UsagePanel({ report, inputTokens, outputTokens, totalTokens }) {
  const coverage = report.priced_call_share;
  const incompleteCoverage = coverage != null && Number(coverage) < 1;
  const estimatedCost = formatEstimatedCost(report.estimated_cost);
  let pricingNote = "";
  if (number(report.calls) === 0) {
    pricingNote = "No calls to price in this window.";
  } else if (Number(coverage) === 0) {
    pricingNote = "No recognized pricing is configured for these models.";
  } else if (incompleteCoverage) {
    pricingNote = "Some calls are not included because pricing or token data is unavailable.";
  }

  return (
    <section className="llm-panel llm-usage-panel" aria-labelledby="llm-usage-heading">
      <div className="llm-panel-heading">
        <div>
          <h2 id="llm-usage-heading">Token consumption</h2>
          <p className="llm-panel-note">{formatCount(totalTokens)} estimated tokens in the selected window.</p>
        </div>
      </div>
      <div className="llm-token-metrics">
        <div><span>Input tokens</span><strong>{formatCount(inputTokens)}</strong></div>
        <div><span>Output tokens</span><strong>{formatCount(outputTokens)}</strong></div>
      </div>
      <div className="llm-token-track" aria-label={`Input ${formatCount(inputTokens)} tokens, output ${formatCount(outputTokens)} tokens`}>
        <span className="llm-token-input" style={{ width: `${totalTokens > 0 ? (inputTokens / totalTokens) * 100 : 0}%` }} />
        <span className="llm-token-output" style={{ width: `${totalTokens > 0 ? (outputTokens / totalTokens) * 100 : 0}%` }} />
      </div>
      <div className="llm-cost-row">
        <span>Estimated cost</span>
        <strong className={report.estimated_cost == null ? "llm-cost-unavailable" : ""}>
          {report.estimated_cost == null ? "Unavailable" : estimatedCost}
        </strong>
      </div>
      {incompleteCoverage ? (
        <div className="llm-coverage-row">
          <span>Known-price coverage</span>
          <strong>{formatRate(coverage)}</strong>
        </div>
      ) : null}
      {pricingNote ? <p className="llm-pricing-note">{pricingNote}</p> : null}
    </section>
  );
}

function ProviderModelTable({ rows }) {
  const models = Array.isArray(rows) ? rows : [];
  return (
    <section className="llm-section" aria-labelledby="llm-model-heading">
      <h2 id="llm-model-heading">Provider / Model</h2>
      {models.length ? (
        <div className="admin-table-wrap">
          <table className="admin-table llm-model-table">
            <thead>
              <tr><th>Provider</th><th>Model</th><th>Calls</th><th>Estimated cost</th></tr>
            </thead>
            <tbody>
              {models.map((row, index) => (
                <tr key={`${row.provider || "unknown"}-${row.model || "unknown"}-${index}`}>
                  <td>{row.provider || "Unknown"}</td>
                  <td>{row.model || "Unknown"}</td>
                  <td>{formatCount(row.calls)}</td>
                  <td>{row.estimated_cost == null ? "Unavailable" : formatEstimatedCost(row.estimated_cost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="llm-empty">No provider or model calls in this window.</p>}
    </section>
  );
}

function number(value) {
  const amount = Number(value);
  return Number.isFinite(amount) ? amount : 0;
}

function formatCount(value) {
  const amount = Number(value);
  return Number.isFinite(amount)
    ? new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(amount)
    : "—";
}

function formatCompactCount(value) {
  const amount = Number(value);
  return Number.isFinite(amount)
    ? new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(amount)
    : "—";
}

function formatLatency(value) {
  if (value == null || value === "") {
    return "—";
  }
  const milliseconds = Number(value);
  if (!Number.isFinite(milliseconds)) {
    return "—";
  }
  return milliseconds < 1000
    ? `${Math.round(milliseconds)} ms`
    : `${(milliseconds / 1000).toFixed(milliseconds < 10000 ? 2 : 1)} s`;
}

function formatBucket(value, windowName) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) {
    return "";
  }
  return windowName === "24h"
    ? new Intl.DateTimeFormat("en-US", { hour: "numeric" }).format(date)
    : new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" }).format(date);
}
