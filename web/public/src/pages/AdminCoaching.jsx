import { useEffect, useState } from "react";
import { loadAdminCoaching } from "../api.js";
import { AdminError, AdminLoading, displayLabel } from "./AdminUi.jsx";

const WINDOWS = [
  ["24h", "24 hours"],
  ["7d", "7 days"],
  ["30d", "30 days"],
];

export function AdminCoachingPage() {
  const [windowName, setWindowName] = useState("24h");
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stopped = false;
    setReport(null);
    setError("");
    loadAdminCoaching({ window: windowName })
      .then((next) => {
        if (!stopped) setReport(next);
      })
      .catch((exc) => {
        if (!stopped) setError(exc.message);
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
          <h1>Coaching</h1>
          <p className="muted">Track candidate selection, report disposition, and publication state.</p>
        </div>
        <WindowSelect value={windowName} onChange={setWindowName} />
      </header>
      <AdminError message={error} />
      {!report && !error ? <AdminLoading /> : null}
      {report ? <CoachingReport report={report} /> : null}
    </section>
  );
}

function CoachingReport({ report }) {
  const selection = report.selection || {};
  const candidates = Number(selection.candidate || 0);
  const llm = report.llm_disposition || {};
  const llmRequested = Number(llm.requested_succeeded || 0) + Number(llm.requested_failed || 0);
  const population = displayLabel(report.population || "unknown");
  return (
    <div className="admin-dashboard-content">
      <p className="admin-window-note">
        {displayLabel(report.window)} window · population: {population} · {report.runs ?? 0} runs.
        These are latest completed runs per submission; the window filters those runs.
      </p>

      <section className="admin-dashboard-section" aria-labelledby="coaching-funnel-title">
        <div className="admin-section-heading">
          <div>
            <h2 id="coaching-funnel-title">Selection funnel</h2>
            <p className="muted">Counts come from the current report response; each step is shown against all candidates.</p>
          </div>
        </div>
        <SelectionFunnel selection={selection} candidates={candidates} />
      </section>

      <div className="admin-observability-grid">
        <section className="admin-dashboard-section" aria-labelledby="coaching-llm-title">
          <div className="admin-section-heading">
            <div>
              <h2 id="coaching-llm-title">LLM disposition</h2>
              <p className="muted">Separate from validation and public disposition.</p>
            </div>
          </div>
          <DispositionList
            rows={[
              ["Requested", llmRequested, `Succeeded + failed · ${llmRequested} requested`],
              ["Succeeded", llm.requested_succeeded, `of ${llmRequested} requested`],
              ["Failed", llm.requested_failed, `of ${llmRequested} requested`],
              ["Not requested", llm.not_requested, `of ${llmRequested + Number(llm.not_requested || 0)} dispositions`],
            ]}
            total={Number(llm.requested_succeeded || 0) + Number(llm.requested_failed || 0) + Number(llm.not_requested || 0)}
          />
        </section>

        <section className="admin-dashboard-section" aria-labelledby="coaching-validation-title">
          <div className="admin-section-heading">
            <div>
              <h2 id="coaching-validation-title">Report validation</h2>
              <p className="muted">Recorded report validation states in this population.</p>
            </div>
          </div>
          <DispositionList rows={objectRows(report.validation)} total={sumValues(report.validation)} />
          <p className="admin-data-limit">
            Failure categories are unavailable: this response does not separate evidence alias, match-time, unsupported-claim,
            schema/report, or knowledge failures, or distinguish validator defects from report defects.
          </p>
        </section>

        <section className="admin-dashboard-section" aria-labelledby="coaching-public-title">
          <div className="admin-section-heading">
            <div>
              <h2 id="coaching-public-title">Public disposition</h2>
              <p className="muted">Recommendation states from reports, separate from LLM success and validation.</p>
            </div>
          </div>
          <DispositionList rows={objectRows(report.public)} total={sumValues(report.public)} />
          <p className="admin-data-limit">These are recommendation states, not delivery events. Separate publication success/failure counters are not returned by this API.</p>
        </section>

        <section className="admin-dashboard-section" aria-labelledby="coaching-coverage-title">
          <div className="admin-section-heading">
            <div>
              <h2 id="coaching-coverage-title">Snapshot and review coverage</h2>
              <p className="muted">Counts are for the same latest-completed-run population.</p>
            </div>
          </div>
          <div className="admin-metrics coaching-coverage-grid">
            <Metric
              label="Missing coaching snapshots"
              value={report.missing_snapshot ?? "—"}
              note={`${report.missing_snapshot ?? "—"} / ${report.runs ?? 0} runs`}
            />
            <Metric
              label="Report review data missing"
              value={report.review_missing ?? "—"}
              note={`Aggregate count · ${report.runs ?? 0} runs in population`}
            />
          </div>
          <SnapshotMix versions={report.snapshot_versions} />
          <p className="admin-data-limit">Schema versions are listed as observed; compatibility is not asserted by this response.</p>
        </section>

        <section className="admin-dashboard-section" aria-labelledby="coaching-human-title">
          <div className="admin-section-heading">
            <div>
              <h2 id="coaching-human-title">Human coaching evaluation</h2>
              <p className="muted">M7 evaluation and human language review</p>
            </div>
          </div>
          <p className="admin-unavailable-state">Not available in the coaching dashboard data</p>
          <p className="admin-data-limit">
            The API does not expose evaluated-match counts, completion status, evidence grounding, usefulness, accuracy,
            actionability, or language-review status. No completed rating aggregate is available here, so no quality score is shown.
          </p>
        </section>
      </div>

      <details className="admin-dashboard-section admin-disclosure">
        <summary>Selection diagnostics</summary>
        <p className="muted">Detailed existing candidate-type and active-factor counts.</p>
        <div className="admin-observability-grid admin-diagnostic-grid">
          <Breakout title="Candidate type" rows={report.by_candidate_type} />
          <Breakout title="Active factor" rows={report.by_factor} />
        </div>
        <p className="admin-data-limit">Unselected requested residual: {report.unselected_requested ?? "—"}.</p>
      </details>
    </div>
  );
}

function SelectionFunnel({ selection, candidates }) {
  const items = [
    ["Candidates", Number(selection.candidate || 0)],
    ["Positive-score candidates", Number(selection.positive_score || 0)],
    ["Selected", Number(selection.selected || 0)],
  ];
  return (
    <div className="coaching-funnel">
      {items.map(([label, count]) => {
        const width = candidates ? Math.max(count > 0 ? 2 : 0, (count / candidates) * 100) : 0;
        return (
          <div className="coaching-funnel-row" key={label}>
            <div className="coaching-funnel-label"><strong>{label}</strong><span>{count} / {candidates} candidates</span></div>
            <div className="coaching-funnel-track" aria-label={`${label}: ${count} of ${candidates}`}>
              <span style={{ width: `${width}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

function DispositionList({ rows, total }) {
  return (
    <div className="coaching-disposition-list">
      {rows.map(([label, count, hint]) => {
        const numeric = Number(count || 0);
        const width = total ? Math.max(numeric > 0 ? 2 : 0, (numeric / total) * 100) : 0;
        return (
          <div className="coaching-disposition-row" key={label}>
            <div className="coaching-disposition-topline">
              <span>{label}</span>
              <strong>{count == null ? "—" : count}</strong>
            </div>
            <div className="coaching-disposition-track" aria-hidden="true"><span style={{ width: `${width}%` }} /></div>
            <small>{hint || `${numeric} / ${total} recorded dispositions`}</small>
          </div>
        );
      })}
      {total === 0 ? <p className="admin-empty-state">No status counts recorded. Check snapshot and review coverage for missing data.</p> : null}
    </div>
  );
}

function Metric({ label, value, note }) {
  return (
    <dl className="admin-card coaching-coverage-card">
      <dt>{label}</dt>
      <dd>{value}</dd>
      <small>{note}</small>
    </dl>
  );
}

function Breakout({ title, rows }) {
  const items = rows || [];
  return (
    <section className="admin-diagnostic-panel">
      <h3>{title}</h3>
      {items.length ? (
        <div className="admin-table-wrap">
          <table className="admin-table">
            <thead><tr><th>Key</th><th>Recommendation</th><th>No recommendation</th><th>Blocked</th><th>Not reviewed</th></tr></thead>
            <tbody>
              {items.map((row) => (
                <tr key={row.key}>
                  <th scope="row">{row.key}</th>
                  <td>{row.recommendation}</td>
                  <td>{row.no_recommendation}</td>
                  <td>{row.blocked}</td>
                  <td>{row.not_reviewed}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="muted">No breakdown rows returned.</p>}
    </section>
  );
}

function SnapshotMix({ versions }) {
  const items = versions || [];
  if (!items.length) return <p className="muted">No snapshot schema versions recorded.</p>;
  return (
    <div className="snapshot-version-list">
      {items.map((item) => (
        <span key={item.snapshot_schema_version}>
          Schema {item.snapshot_schema_version}: <strong>{item.runs}</strong> runs
        </span>
      ))}
    </div>
  );
}

function objectRows(counts) {
  return Object.entries(counts || {}).map(([label, count]) => [displayLabel(label), count]);
}

function sumValues(counts) {
  return Object.values(counts || {}).reduce((total, value) => total + Number(value || 0), 0);
}

export function WindowSelect({ value, onChange }) {
  return (
    <form className="admin-filters admin-window-filter">
      <label>
        Reporting window
        <select value={value} onChange={(event) => onChange(event.target.value)}>
          {WINDOWS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </label>
    </form>
  );
}
