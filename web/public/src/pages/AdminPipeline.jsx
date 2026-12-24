import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { loadAdminPipeline, loadAdminPipelineFailures } from "../api.js";
import { formatRate, sampleNote } from "./adminFormat.js";
import {
  AdminError,
  AdminLoading,
  displayLabel,
  formatDate,
  formatDuration,
} from "./AdminUi.jsx";

export function AdminPipelinePage() {
  const [windowName, setWindowName] = useState("24h");
  const [status, setStatus] = useState("");
  const [report, setReport] = useState(null);
  const [failures, setFailures] = useState(null);
  const [error, setError] = useState("");
  const [failureError, setFailureError] = useState("");

  useEffect(() => {
    let stopped = false;
    setReport(null);
    setError("");
    loadAdminPipeline({ window: windowName, status })
      .then((next) => {
        if (!stopped) setReport(next);
      })
      .catch((exc) => {
        if (!stopped) setError(exc.message);
      });
    return () => {
      stopped = true;
    };
  }, [windowName, status]);

  useEffect(() => {
    let stopped = false;
    setFailures(null);
    setFailureError("");
    loadAdminPipelineFailures({ window: windowName, limit: 12 })
      .then((next) => {
        if (!stopped) setFailures(Array.isArray(next?.items) ? next.items : []);
      })
      .catch((exc) => {
        if (!stopped) setFailureError(exc.message);
      });
    return () => {
      stopped = true;
    };
  }, [windowName]);

  return (
    <section className="admin-dashboard">
      <header className="admin-dashboard-heading">
        <div>
          <p className="admin-eyebrow">Operations</p>
          <h1>Pipeline</h1>
          <p className="muted">Processing health, stage performance, and recent failures.</p>
        </div>
        <form className="admin-filters admin-window-filter">
          <label>
            Reporting window
            <select value={windowName} onChange={(event) => setWindowName(event.target.value)}>
              <option value="24h">24 hours</option>
              <option value="7d">7 days</option>
              <option value="30d">30 days</option>
            </select>
          </label>
          <label>
            Execution status
            <select value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">All statuses</option>
              <option value="completed">Completed</option>
              <option value="failed">Failed</option>
              <option value="interrupted">Interrupted</option>
              <option value="running">Running</option>
            </select>
          </label>
        </form>
      </header>
      <AdminError message={error} />
      {!report && !error ? <AdminLoading /> : null}
      {report ? <PipelineReport report={report} failures={failures} failureError={failureError} /> : null}
    </section>
  );
}

function PipelineReport({ report, failures, failureError }) {
  const rates = report.rates || {};
  const scatterPoints = report.scatter?.points || [];
  const selectedExecutions = Number(rates.terminal_runs || 0) + Number(report.in_flight || 0);
  return (
    <div className="admin-dashboard-content">
      <p className="admin-window-note">
        {displayLabel(report.window)} window · {selectedExecutions} matching executions. Outcome rates
        use terminal executions only; in-flight records are excluded from those denominators.
      </p>

      <section className="admin-dashboard-section" aria-labelledby="pipeline-health-title">
        <div className="admin-section-heading">
          <div>
            <h2 id="pipeline-health-title">Processing health</h2>
            <p className="muted">Historical outcomes and timings, with the current queue shown separately.</p>
          </div>
        </div>
        <div className="admin-metrics pipeline-health-grid">
          <Metric
            label="Completed rate"
            value={formatRate(rates.completed_rate)}
            note={terminalNote(rates.completed, rates.terminal_runs)}
            tone="good"
          />
          <Metric
            label="Failure rate"
            value={formatRate(rates.failure_rate)}
            note={terminalNote(rates.failed, rates.terminal_runs)}
            tone={Number(rates.failed) > 0 ? "bad" : ""}
          />
          <Metric
            label="Interrupted rate"
            value={formatRate(rates.interrupted_rate)}
            note={terminalNote(rates.interrupted, rates.terminal_runs)}
            tone={Number(rates.interrupted) > 0 ? "warning" : ""}
          />
          <Metric
            label="Median processing"
            value={formatDuration(report.processing?.median_seconds)}
            note={`${report.processing?.n ?? 0} timed executions`}
          />
          <Metric
            label="Median queue wait"
            value={formatDuration(report.queue_wait?.median_seconds)}
            note={`${report.queue_wait?.n ?? 0} timed executions`}
          />
          <Metric label="Current queued" value={report.current_queue_depth ?? "—"} note="Live queue count" tone="live" />
          <Metric
            label="In-flight in window"
            value={report.in_flight ?? "—"}
            note="Window and status filters apply; not a live total"
            tone="live"
          />
        </div>
      </section>

      <section className="admin-dashboard-section" aria-labelledby="pipeline-stages-title">
        <div className="admin-section-heading">
          <div>
            <h2 id="pipeline-stages-title">Stage performance</h2>
            <p className="muted">Bars are scaled to the slowest stage median in this window.</p>
          </div>
        </div>
        <StageTable stages={report.stages || []} />
      </section>

      <section className="admin-dashboard-section" aria-labelledby="pipeline-integrity-title">
        <div className="admin-section-heading">
          <div>
            <h2 id="pipeline-integrity-title">Analysis integrity</h2>
            <p className="muted">Available pipeline diagnostics are retained below. Missing data is called out explicitly.</p>
          </div>
        </div>
        <div className="admin-integrity-grid">
          <IntegrityItem label="Game flow snapshots" value="Unavailable in Pipeline response" />
          <IntegrityItem label="Snapshot schema compatibility" value="Unavailable in Pipeline response" />
          <IntegrityItem label="Evidence completeness" value="Not measured by this response" />
          <IntegrityItem label="Artifact-specific failures" value="Unavailable; stage failures are shown above" />
          <IntegrityItem label="Detection and Fusion" value="Timing diagnostics only; error counts unavailable" />
        </div>
        <details className="admin-disclosure">
          <summary>Analyze timing diagnostics</summary>
          <Diagnostics value={report.diagnostics || {}} />
        </details>
      </section>

      <section className="admin-dashboard-section" aria-labelledby="pipeline-failures-title">
        <div className="admin-section-heading">
          <div>
            <h2 id="pipeline-failures-title">Recent failed and interrupted executions</h2>
            <p className="muted">
              Latest failure records in the selected window; the status filter above applies to Pipeline metrics, not this list.
              Processing duration is shown only when the run is present in the timing sample.
            </p>
          </div>
        </div>
        <FailureTable
          items={failures}
          error={failureError}
          scatterPoints={scatterPoints}
        />
      </section>

      <section className="admin-dashboard-section" aria-labelledby="pipeline-volume-title">
        <div className="admin-section-heading">
          <div>
            <h2 id="pipeline-volume-title">Execution volume</h2>
            <p className="muted">Historical jobs per bucket. Bucket-level rate denominators and timing sample sizes are not returned.</p>
          </div>
        </div>
        <SeriesChart points={report.series || []} />
        <SeriesTable points={report.series || []} />
      </section>

      <details className="admin-dashboard-section admin-disclosure">
        <summary>Pipeline and vision configuration comparisons</summary>
        <p className="muted">Observed group comparisons are descriptive and do not establish a cause.</p>
        <VersionTable rows={report.versions || []} />
      </details>

      <details className="admin-dashboard-section admin-disclosure">
        <summary>Processing time versus video duration</summary>
        <ScatterPlot scatter={report.scatter || {}} />
      </details>
    </div>
  );
}

function terminalNote(count, denominator) {
  return denominator ? `${count ?? 0} / ${denominator} terminal executions` : "No terminal executions in window";
}

function Metric({ label, value, note, tone = "" }) {
  return (
    <dl className={`admin-card pipeline-kpi ${tone ? `pipeline-kpi-${tone}` : ""}`}>
      <dt>{label}</dt>
      <dd>{value ?? "—"}</dd>
      <small>{note}</small>
    </dl>
  );
}

function IntegrityItem({ label, value }) {
  return (
    <div className="pipeline-integrity-item">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function StageTable({ stages }) {
  const sorted = useMemo(() => [...stages].sort((a, b) => (b.median_seconds || 0) - (a.median_seconds || 0)), [stages]);
  const maximum = Math.max(0, ...sorted.map((stage) => Number(stage.median_seconds || 0)));
  if (!stages.length) return <p className="muted">No completed stage timing records for this filter.</p>;
  return (
    <div className="admin-table-wrap">
      <table className="admin-table pipeline-stage-table">
        <thead>
          <tr><th>Stage</th><th>Median duration</th><th>p95</th><th>Jobs</th><th>Nonzero exits</th><th>Terminal failures</th></tr>
        </thead>
        <tbody>
          {sorted.map((stage) => {
            const width = maximum ? Math.max(2, (Number(stage.median_seconds || 0) / maximum) * 100) : 0;
            return (
              <tr key={stage.stage}>
                <th scope="row">{displayLabel(stage.stage)}</th>
                <td>
                  <div className="pipeline-stage-duration">
                    <span className="pipeline-stage-track"><span style={{ width: `${width}%` }} /></span>
                    <strong>{formatDuration(stage.median_seconds)}</strong>
                  </div>
                </td>
                <td>{formatDuration(stage.p95_seconds)}</td>
                <td>{stage.jobs ?? 0}</td>
                <td>{stage.nonzero_exits ?? 0}</td>
                <td>{stage.terminal_failures ?? 0}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Diagnostics({ value }) {
  return (
    <dl className="admin-details">
      <div><dt>Decode median</dt><dd>{formatDuration(value.decode_median)}</dd></div>
      <div><dt>Detector median</dt><dd>{formatDuration(value.detectors_median)}</dd></div>
      <div><dt>Fusion median</dt><dd>{formatDuration(value.fusion_median)}</dd></div>
      <div><dt>Analyze outside vision</dt><dd>{formatDuration(value.analyze_non_vision_median)}</dd></div>
      <div><dt>Executions missing vision diagnostic breakdown</dt><dd>{value.missing_breakdown ?? "—"}</dd></div>
    </dl>
  );
}

function FailureTable({ items, error, scatterPoints }) {
  const durations = new Map(scatterPoints.map((point) => [point.run_id, point.processing_seconds]));
  if (error) return <p className="muted">Failure records unavailable: {error}</p>;
  if (!items) return <p className="muted">Loading failure records…</p>;
  if (!items.length) return <p className="muted">No failed or interrupted executions in this window.</p>;
  return (
    <div className="admin-table-wrap">
      <table className="admin-table">
        <thead>
          <tr><th>Submission</th><th>Status</th><th>Failed stage</th><th>Processing</th><th>Created at</th><th>Error summary</th></tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const duration = durations.get(item.run_id);
            const errorSummary = [item.error_code, item.diagnostic].filter(Boolean).map(displayLabel).join(" · ");
            return (
              <tr key={item.run_id}>
                <td><Link to={`/admin/requests/${encodeURIComponent(item.submission_id)}`}>{item.submission_id}</Link></td>
                <td><span className={`admin-status status-${item.status || "unknown"}`}>{displayLabel(item.status)}</span></td>
                <td>{item.failed_stage ? displayLabel(item.failed_stage) : "Not recorded"}</td>
                <td>{duration == null ? "Not in timing sample" : formatDuration(duration)}</td>
                <td>{formatDate(item.created_at)}</td>
                <td className="pipeline-error-summary">{errorSummary || "No summary recorded"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function SeriesChart({ points }) {
  const maximum = Math.max(1, ...points.map((point) => point.jobs || 0));
  const width = 640;
  const height = 140;
  const bar = points.length ? width / points.length : width;
  return (
    <svg className="admin-chart pipeline-volume-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Jobs per bucket">
      {points.map((point, index) => {
        const barHeight = ((point.jobs || 0) / maximum) * (height - 8);
        return (
          <rect key={point.bucket} x={index * bar + 1} y={height - barHeight} width={Math.max(1, bar - 2)} height={barHeight}>
            <title>{`${formatDate(point.bucket)}: ${point.jobs} jobs`}</title>
          </rect>
        );
      })}
    </svg>
  );
}

function SeriesTable({ points }) {
  return (
    <div className="admin-table-wrap">
      <table className="admin-table">
        <thead>
          <tr><th>Bucket</th><th>Jobs</th><th>Processing median</th><th>Queue wait median</th></tr>
        </thead>
        <tbody>
          {points.map((point) => (
            <tr key={point.bucket}>
              <td>{formatDate(point.bucket)}</td>
              <td>{point.jobs ?? 0}</td>
              <td>{formatDuration(point.processing_median)}</td>
              <td>{formatDuration(point.queue_wait_median)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function VersionTable({ rows }) {
  return (
    <div className="admin-table-wrap">
      <table className="admin-table">
        <caption>Execution n includes all statuses. Outcome rates use terminal executions, but terminal denominators are not returned per configuration.</caption>
        <thead>
          <tr><th>Pipeline</th><th>Vision config</th><th>Executions</th><th>Failure rate</th><th>Interrupted rate</th><th>Median processing</th></tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={`${row.pipeline_version}-${row.vision_config_hash}`} className={row.sample === "insufficient" ? "admin-insufficient" : undefined}>
              <td>{row.pipeline_version}</td>
              <td>{row.vision_config_hash}</td>
              <td>{sampleNote(row.n)}</td>
              <td>{formatRate(row.failure_rate)}</td>
              <td>{formatRate(row.interrupted_rate)}</td>
              <td>{formatDuration(row.median_processing)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ScatterPlot({ scatter }) {
  const points = scatter.points || [];
  return (
    <>
      <p className="muted">
        Showing {scatter.shown ?? 0} of {scatter.total ?? 0}; exceptional runs included first ({scatter.exceptional_total ?? 0}).
        Sampling mode: {displayLabel(scatter.mode)}.
      </p>
      <div className="admin-table-wrap">
        <table className="admin-table">
          <thead><tr><th>Submission</th><th>Status</th><th>Processing</th><th>Video</th><th>Timing</th></tr></thead>
          <tbody>
            {points.map((point) => (
              <tr key={point.run_id}>
                <td><Link to={`/admin/requests/${encodeURIComponent(point.submission_id)}`}>{point.submission_id}</Link></td>
                <td>{displayLabel(point.status)}</td>
                <td>{formatDuration(point.processing_seconds)}</td>
                <td>{formatDuration(point.video_seconds)}</td>
                <td>{point.timing_inconsistent ? "Inconsistent" : "Consistent"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
