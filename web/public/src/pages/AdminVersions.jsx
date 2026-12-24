import { useEffect, useState } from "react";
import { loadAdminVersions } from "../api.js";
import { formatAverage, formatRate, MIN_COMPARISON_N } from "./adminFormat.js";
import { WindowSelect } from "./AdminCoaching.jsx";
import { AdminError, AdminLoading, formatDuration } from "./AdminUi.jsx";

const DEFAULT_FILTERS = {
  pipeline: "all",
  providerModel: "all",
  vision: "all",
  importance: "all",
};

export function AdminVersionsPage() {
  const [windowName, setWindowName] = useState("24h");
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stopped = false;
    setReport(null);
    setError("");
    loadAdminVersions({ window: windowName })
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
    <section className="versions-page">
      <header className="versions-page-heading">
        <div>
          <h1>Runtime Configuration Analysis</h1>
          <p>Observed pipeline and configuration groups</p>
        </div>
        <WindowSelect value={windowName} onChange={setWindowName} />
      </header>
      <p className="versions-data-note">
        The API returns up to 50 groups for this window; overview totals sum the groups shown. Execution metrics
        use the selected window, while coaching output uses each submission’s latest completed run. These records
        describe observed configurations, not software releases or deployment events.
      </p>
      <AdminError message={error} />
      {!report && !error ? <AdminLoading /> : null}
      {report ? <VersionsOverview report={report} windowName={windowName} /> : null}
    </section>
  );
}

function VersionsOverview({ report, windowName }) {
  const [filters, setFilters] = useState(DEFAULT_FILTERS);
  const [comparisonMetric, setComparisonMetric] = useState("median_processing_seconds");
  const rows = Array.isArray(report.rows) ? report.rows : [];
  const visibleRows = rows.filter((row) => matchesFilters(row, filters));
  const visibleGroups = groupByPipeline(visibleRows);
  const executions = sum(rows, "n");
  const completed = sum(rows, "completed_submissions");
  const knownPipelineCount = new Set(
    rows.map((row) => normalized(row.pipeline_version)).filter(Boolean),
  ).size;
  const unknownPipelineRows = rows.filter((row) => !normalized(row.pipeline_version)).length;

  return (
    <div className="versions-dashboard">
      <section className="versions-overview" aria-label="Configuration overview">
        <OverviewMetric label="Observed configuration groups" value={formatCount(rows.length)} />
        <OverviewMetric
          label="Pipeline versions represented"
          value={formatCount(knownPipelineCount)}
          detail={unknownPipelineRows
            ? `${formatCount(unknownPipelineRows)} unknown ${plural(unknownPipelineRows, "group")}`
            : ""}
        />
        <OverviewMetric label="Total executions" value={formatCount(executions)} detail="Across returned groups" />
        <OverviewMetric label="Completed submissions" value={formatCount(completed)} detail="Across returned groups" />
      </section>

      <ConfigurationFilters rows={rows} filters={filters} onChange={setFilters} />

      <ComparisonPanel
        rows={visibleRows}
        metric={comparisonMetric}
        onMetricChange={setComparisonMetric}
      />

      <section className="versions-list-section" aria-labelledby="versions-groups-heading">
        <div className="versions-list-heading">
          <div>
            <h2 id="versions-groups-heading">Pipeline versions and configuration variants</h2>
            <p>
              {formatCount(visibleRows.length)} of {formatCount(rows.length)} observed configuration groups shown.
              Expand a pipeline to inspect its variants and their metrics.
            </p>
          </div>
          <span className="versions-period">{windowLabel(windowName)}</span>
        </div>
        {visibleGroups.length ? (
          <div className="versions-pipeline-list">
            {visibleGroups.map((group) => (
              <PipelineGroup key={group.key} group={group} />
            ))}
          </div>
        ) : (
          <p className="versions-empty">
            {rows.length ? "No configuration groups match these filters." : "No version groups were recorded in this window."}
          </p>
        )}
      </section>
    </div>
  );
}

function ConfigurationFilters({ rows, filters, onChange }) {
  const pipelineOptions = uniqueOptions(rows, (row) => normalized(row.pipeline_version), (value) => value || "Unknown pipeline version");
  const modelOptions = uniqueOptions(rows, providerModelKey, providerModelLabel);
  const visionOptions = uniqueOptions(rows, (row) => normalized(row.vision_config_hash), (value) => shortConfig(value));
  const importanceOptions = uniqueOptions(rows, (row) => normalized(row.importance_config_hash), (value) => shortConfig(value));

  function setFilter(key, value) {
    onChange((current) => ({ ...current, [key]: value }));
  }

  return (
    <section className="versions-filters" aria-label="Filter configuration groups">
      <div className="versions-filters-heading">
        <h2>Filter groups</h2>
        {Object.values(filters).some((value) => value !== "all") ? (
          <button className="versions-clear-filters" type="button" onClick={() => onChange(DEFAULT_FILTERS)}>
            Clear filters
          </button>
        ) : null}
      </div>
      <div className="versions-filter-grid">
        <FilterSelect
          label="Pipeline version"
          value={filters.pipeline}
          options={pipelineOptions}
          onChange={(value) => setFilter("pipeline", value)}
        />
        <FilterSelect
          label="Provider / model"
          value={filters.providerModel}
          options={modelOptions}
          onChange={(value) => setFilter("providerModel", value)}
        />
        <FilterSelect
          label="Vision configuration"
          value={filters.vision}
          options={visionOptions}
          onChange={(value) => setFilter("vision", value)}
        />
        <FilterSelect
          label="Importance configuration"
          value={filters.importance}
          options={importanceOptions}
          onChange={(value) => setFilter("importance", value)}
        />
      </div>
    </section>
  );
}

function FilterSelect({ label, value, options, onChange }) {
  return (
    <label className="versions-filter">
      <span>{label}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="all">All</option>
        {options.map((option) => (
          <option key={option.value} value={option.value}>{option.label}</option>
        ))}
      </select>
    </label>
  );
}

function PipelineGroup({ group }) {
  const executions = sum(group.rows, "n");
  const unknown = group.pipelineVersion == null;
  return (
    <details className="version-pipeline-group">
      <summary>
        <span className="version-pipeline-mark" aria-hidden="true">{unknown ? "?" : "P"}</span>
        <span className="version-pipeline-summary">
          <strong>{unknown ? "Unknown pipeline version" : `Pipeline ${group.pipelineVersion}`}</strong>
          <small>{formatCount(group.rows.length)} {plural(group.rows.length, "variant")} · {formatCount(executions)} {plural(executions, "execution")}</small>
        </span>
        <span className="version-expand-label">View variants</span>
      </summary>
      <div className="version-variant-list">
        {group.rows.map((row, index) => (
          <ConfigurationVariant key={configurationKey(row, index)} row={row} />
        ))}
      </div>
    </details>
  );
}

function ConfigurationVariant({ row }) {
  const count = finiteOrNull(row.n);
  const completed = finiteOrNull(row.completed_submissions);
  const lowSample = count != null && count < MIN_COMPARISON_N;
  const lowOutputSample = completed != null && completed > 0 && completed < MIN_COMPARISON_N;
  const sampleText = count == null ? "Sample unavailable" : `n=${formatCount(count)}`;
  const title = variantTitle(row);
  return (
    <details className="version-variant">
      <summary>
        <span className="version-variant-main">
          <strong>{providerModelLabel(providerModelKey(row))}</strong>
          <span className="version-variant-configs">
            <ConfigTag label="Evidence" value={normalized(row.evidence_version)} />
            <ConfigTag label="Vision" value={normalized(row.vision_config_hash)} />
            <ConfigTag label="Importance" value={normalized(row.importance_config_hash)} />
          </span>
        </span>
        <span className="version-variant-at-a-glance">
          <span>{sampleText}{lowSample ? <em title="Small samples can produce unstable rates and medians."> · low sample</em> : null}</span>
          <span>{formatDuration(row.median_processing_seconds)} median</span>
          <span>{formatRate(row.failure_rate)} fail</span>
          <span>{formatRate(row.interrupted_rate)} interrupted</span>
        </span>
      </summary>
      <div className="version-variant-details">
        <section className="version-identifiers" aria-label={`Configuration details for ${title}`}>
          <Fingerprint label="Pipeline evidence" value={row.evidence_version} />
          <Fingerprint label="Vision configuration" value={row.vision_config_hash} />
          <Fingerprint label="Importance configuration" value={row.importance_config_hash} />
        </section>
        <section className="version-variant-metrics" aria-label="Configuration metrics">
          <VersionMetric label="Executions" value={formatCount(row.n)} />
          <VersionMetric label="Completed submissions" value={formatCount(row.completed_submissions)} />
          <VersionMetric label="Failure rate" value={formatRate(row.failure_rate)} />
          <VersionMetric label="Interrupted rate" value={formatRate(row.interrupted_rate)} />
          <VersionMetric label="Median processing" value={formatDuration(row.median_processing_seconds)} />
          <VersionMetric label="Recommendations per submission" value={formatAverage(row.recommendations_per_submission)} />
          <VersionMetric label="Blocked rate" value={formatRate(row.blocked_rate)} />
          <VersionMetric label="Snapshot coverage" value={formatRate(row.snapshot_coverage)} />
        </section>
        <p className="version-output-sample">
          Output sample: {completed == null ? "unavailable" : `n=${formatCount(completed)}`}
          {lowOutputSample ? " · low sample" : ""}
        </p>
      </div>
    </details>
  );
}

function ComparisonPanel({ rows, metric, onMetricChange }) {
  const candidates = rows
    .filter((row) => finiteOrNull(row[metric]) != null)
    .sort((left, right) => (finiteOrNull(right.n) || 0) - (finiteOrNull(left.n) || 0));
  const visible = candidates.slice(0, 10);
  const maximum = Math.max(0, ...visible.map((row) => finiteOrNull(row[metric]) || 0));
  const hasComparison = visible.length > 1;

  return (
    <section className="versions-comparison" aria-labelledby="versions-comparison-heading">
      <div className="versions-comparison-header">
        <div>
          <h2 id="versions-comparison-heading">Variant comparison</h2>
          <p>Descriptive measurements only. Low-sample results are flagged; they do not establish a regression.</p>
        </div>
        <label className="versions-comparison-select">
          <span>Measure</span>
          <select value={metric} onChange={(event) => onMetricChange(event.target.value)}>
            <option value="median_processing_seconds">Median processing</option>
            <option value="failure_rate">Failure rate</option>
            <option value="interrupted_rate">Interrupted rate</option>
          </select>
        </label>
      </div>
      {hasComparison ? (
        <>
          <div className="versions-comparison-list">
            {visible.map((row, index) => {
              const value = finiteOrNull(row[metric]);
              const width = maximum > 0 ? (value / maximum) * 100 : 0;
              const count = finiteOrNull(row.n);
              const low = count != null && count < MIN_COMPARISON_N;
              return (
                <div className="versions-comparison-row" key={configurationKey(row, index)}>
                  <div className="versions-comparison-label">
                    <strong>{variantTitle(row)}</strong>
                    <span>
                      {formatComparisonValue(metric, value)} · {count == null ? "n unavailable" : `n=${formatCount(count)}`}
                      {low ? <em> · low sample</em> : null}
                    </span>
                  </div>
                  <div className="versions-comparison-track" aria-hidden="true">
                    <span style={{ width: `${width}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
          {candidates.length > visible.length ? (
            <p className="versions-comparison-note">
              Showing the {formatCount(visible.length)} variants with the most executions. Filter by configuration to inspect others.
            </p>
          ) : null}
        </>
      ) : (
        <p className="versions-comparison-note">At least two visible variants with this measurement are needed for comparison.</p>
      )}
    </section>
  );
}

function Fingerprint({ label, value }) {
  const display = normalized(value);
  if (!display) {
    return <div className="version-identifier"><span>{label}</span><code>Not recorded</code></div>;
  }
  return (
    <div className="version-identifier">
      <span>{label}</span>
      <code>{display}</code>
      {display.length > 22 ? <CopyValue value={display} label={`Copy full ${label.toLowerCase()}`} /> : null}
    </div>
  );
}

function CopyValue({ value, label }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }
  return (
    <button
      className="version-copy-button"
      type="button"
      aria-label={label}
      onClick={copy}
    >
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

function ConfigTag({ label, value }) {
  return (
    <span className="version-config-tag">
      <b>{label}</b> {shortConfig(value)}
    </span>
  );
}

function OverviewMetric({ label, value, detail }) {
  return (
    <div className="versions-overview-metric">
      <strong>{value}</strong>
      <span>{label}</span>
      {detail ? <small>{detail}</small> : null}
    </div>
  );
}

function VersionMetric({ label, value }) {
  return (
    <div className="version-metric">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function groupByPipeline(rows) {
  const groups = new Map();
  rows.forEach((row) => {
    const pipelineVersion = normalized(row.pipeline_version);
    const key = pipelineVersion == null ? "unknown-pipeline" : `pipeline:${pipelineVersion}`;
    if (!groups.has(key)) {
      groups.set(key, { key, pipelineVersion, rows: [] });
    }
    groups.get(key).rows.push(row);
  });
  return [...groups.values()].sort((left, right) => {
    if (left.pipelineVersion == null) return 1;
    if (right.pipelineVersion == null) return -1;
    return right.pipelineVersion.localeCompare(left.pipelineVersion, undefined, { numeric: true });
  });
}

function matchesFilters(row, filters) {
  return (
    matchesValue(normalized(row.pipeline_version), filters.pipeline)
    && matchesValue(providerModelKey(row), filters.providerModel)
    && matchesValue(normalized(row.vision_config_hash), filters.vision)
    && matchesValue(normalized(row.importance_config_hash), filters.importance)
  );
}

function matchesValue(value, filter) {
  return filter === "all" || JSON.stringify(value) === filter;
}

function uniqueOptions(rows, getValue, getLabel) {
  const values = new Map();
  rows.forEach((row) => {
    const value = getValue(row);
    const serialized = JSON.stringify(value);
    values.set(serialized, { value: serialized, label: getLabel(value) });
  });
  return [...values.values()].sort((left, right) => left.label.localeCompare(right.label, undefined, { numeric: true }));
}

function providerModelKey(row) {
  return [normalized(row.provider), normalized(row.model)];
}

function providerModelLabel(value) {
  if (!Array.isArray(value)) return "Unknown provider / model";
  return `${value[0] || "Unknown provider"} · ${value[1] || "Unknown model"}`;
}

function variantTitle(row) {
  const providerModel = providerModelLabel(providerModelKey(row));
  const evidence = `Evidence ${shortConfig(normalized(row.evidence_version))}`;
  const vision = `Vision ${shortConfig(normalized(row.vision_config_hash))}`;
  const importance = `Importance ${shortConfig(normalized(row.importance_config_hash))}`;
  return `${providerModel} · ${evidence} · ${vision} · ${importance}`;
}

function configurationKey(row, index) {
  return JSON.stringify([
    normalized(row.pipeline_version),
    normalized(row.evidence_version),
    normalized(row.vision_config_hash),
    normalized(row.importance_config_hash),
    normalized(row.provider),
    normalized(row.model),
    index,
  ]);
}

function shortConfig(value) {
  if (value == null || value === "") return "Unknown";
  const text = String(value);
  return text.length > 18 ? `${text.slice(0, 8)}…${text.slice(-5)}` : text;
}

function normalized(value) {
  return value == null || value === "" ? null : String(value);
}

function finiteOrNull(value) {
  if (value == null || value === "") return null;
  const amount = Number(value);
  return Number.isFinite(amount) ? amount : null;
}

function sum(rows, key) {
  return rows.reduce((total, row) => total + (finiteOrNull(row[key]) ?? 0), 0);
}

function formatCount(value) {
  const amount = finiteOrNull(value);
  return amount == null
    ? "—"
    : new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(amount);
}

function formatComparisonValue(metric, value) {
  if (value == null) return "Unavailable";
  if (metric === "median_processing_seconds") return formatDuration(value);
  return formatRate(value);
}

function plural(value, singular) {
  return Number(value) === 1 ? singular : `${singular}s`;
}

function windowLabel(value) {
  return ({ "24h": "Last 24 hours", "7d": "Last 7 days", "30d": "Last 30 days" })[value] || value || "Selected window";
}
