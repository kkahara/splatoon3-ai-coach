import { useEffect, useMemo, useRef, useState } from "react";
import "./markerDiagnosis.css";

const STAGES = [["raw", "Raw candidates"], ["shape_scale", "Shape and scale"], ["stage_polygon", "Stage polygon"], ["nameplate_context", "Nameplate context"]];
const defaultReview = { cues: { nameplate: "", triangle: "", weapon: "", team_color: "" }, name_readability: "", primary_failure: "", secondary_failures: [], nonmatch_class: "", note: "" };
const readDecision = (item) => item?.review?.review?.triangle_outcome || "";

export function MarkerDiagnosisPage() {
  const [items, setItems] = useState([]), [selectedId, setSelectedId] = useState(""), [experiment, setExperiment] = useState(null);
  const [candidateId, setCandidateId] = useState(""), [correction, setCorrection] = useState(null), [correctionMode, setCorrectionMode] = useState(false);
  const [stage, setStage] = useState("raw"), [message, setMessage] = useState(""), [busy, setBusy] = useState(false);
  const [pan, setPan] = useState({ x: 0, y: 0, scale: 1 }), [drag, setDrag] = useState(null);
  const [cropZoom, setCropZoom] = useState(1), [cropOffset, setCropOffset] = useState({ x: 0, y: 0 });
  const cropDrag = useRef(null), suppressCropClick = useRef(false);
  const [layers, setLayers] = useState({ humans: true, proposals: true, clean: false });
  const viewport = useRef(null), revisionById = useRef({});
  const players = useMemo(() => items.filter((item) => item.kind === "player"), [items]);
  const selected = players.find((item) => item.item_id === selectedId);
  const decision = readDecision(selected);
  const frame = experiment?.frames.find((entry) => entry.frame_id === selected?.frame_id);
  const [cx, cy] = selected?.center_px || [0, 0];
  const candidates = (frame?.candidates || []).filter((candidate) => candidate[stage] && Math.hypot(candidate.center_px[0] - cx, candidate.center_px[1] - cy) <= 130).sort((a, b) => Math.hypot(a.center_px[0] - cx, a.center_px[1] - cy) - Math.hypot(b.center_px[0] - cx, b.center_px[1] - cy));
  const picked = candidates.find((candidate) => candidate.candidate_id === candidateId);
  const crop = { w: 320 / cropZoom, h: 240 / cropZoom };
  crop.x = Math.max(0, Math.min(1920 - crop.w, cx - crop.w / 2 + cropOffset.x));
  crop.y = Math.max(0, Math.min(1080 - crop.h, cy - crop.h / 2 + cropOffset.y));

  useEffect(() => {
    Promise.all([
      fetch("/api/marker-diagnosis").then((r) => { if (!r.ok) throw new Error(`Load failed (${r.status})`); return r.json(); }),
      fetch("/api/marker-diagnosis/triangle-recovery").then((r) => { if (!r.ok) throw new Error(`Triangle candidates unavailable (${r.status})`); return r.json(); }),
    ]).then(([queue, experimentData]) => {
      const playerItems = queue.items.filter((item) => item.kind === "player");
      revisionById.current = Object.fromEntries(playerItems.map((item) => [item.item_id, item.review?.revision || 0]));
      setItems(queue.items); setExperiment(experimentData);
      const first = playerItems.find((item) => !readDecision(item)) || playerItems[0];
      if (first) setSelectedId(first.item_id);
    }).catch((error) => setMessage(error.message));
  }, []);
  useEffect(() => { setCandidateId(""); setCorrection(null); setCorrectionMode(false); setMessage(""); }, [selectedId]);
  useEffect(() => {
    if (!selected) return;
    const saved = selected.review?.review;
    if (saved?.triangle_candidate_id) setCandidateId(saved.triangle_candidate_id);
    if (saved?.corrected_triangle_tip_px) setCorrection(saved.corrected_triangle_tip_px);
  }, [selected?.item_id, selected?.review?.revision]);
  const index = players.findIndex((item) => item.item_id === selectedId);
  function choose(item) { if (item && item.kind === "player") setSelectedId(item.item_id); }
  function advance() { const next = players[index + 1]; if (next) choose(next); else setMessage("You have reached the last annotated player."); }
  function goBack() { if (players[index - 1]) choose(players[index - 1]); }
  function onCropClick(event) {
    if (suppressCropClick.current) { suppressCropClick.current = false; return; }
    if (!correctionMode || !viewport.current) return;
    const [x, y] = cropPoint(event.clientX, event.clientY);
    setCorrection([Number(x.toFixed(1)), Number(y.toFixed(1))]); setMessage("Triangle tip marked. Save your No decision.");
  }
  function cropPoint(clientX, clientY) {
    const svg = viewport.current?.querySelector("svg");
    if (svg?.getScreenCTM && svg?.createSVGPoint) {
      const matrix = svg.getScreenCTM();
      if (matrix) {
        const point = svg.createSVGPoint();
        point.x = clientX; point.y = clientY;
        const source = point.matrixTransform(matrix.inverse());
        return [source.x, source.y];
      }
    }
    const svgRect = svg?.getBoundingClientRect();
    const rect = svgRect?.width ? svgRect : viewport.current.getBoundingClientRect();
    return [crop.x + (clientX - rect.left) / rect.width * crop.w, crop.y + (clientY - rect.top) / rect.height * crop.h];
  }
  function onCropPointerDown(event) {
    if (event.button !== 0) return;
    if (event.target.closest?.(".md-triangle-candidate")) return;
    const svgRect = viewport.current.querySelector("svg").getBoundingClientRect();
    const rect = svgRect.width ? svgRect : event.currentTarget.getBoundingClientRect();
    cropDrag.current = { pointer: event.pointerId, x: event.clientX, y: event.clientY, rect, moved: false };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  }
  function onCropPointerMove(event) {
    const current = cropDrag.current;
    if (!current || current.pointer !== event.pointerId || !(event.buttons & 1)) return;
    const dx = event.clientX - current.x, dy = event.clientY - current.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) current.moved = true;
    if (!current.moved) return;
    suppressCropClick.current = true;
    setCropOffset((offset) => ({ x: offset.x - dx * crop.w / current.rect.width, y: offset.y - dy * crop.h / current.rect.height }));
    current.x = event.clientX; current.y = event.clientY;
  }
  function onCropPointerEnd() { if (cropDrag.current?.moved) suppressCropClick.current = true; cropDrag.current = null; }
  function onCropWheel(event) { event.preventDefault(); setCropZoom((zoom) => Math.max(1, Math.min(5, zoom * (event.deltaY < 0 ? 1.15 : 1 / 1.15)))); }
  function stepCandidate(delta) {
    if (!candidates.length) return;
    const current = candidates.findIndex((candidate) => candidate.candidate_id === candidateId);
    const next = Math.max(0, Math.min(candidates.length - 1, (current < 0 ? 0 : current) + delta));
    setCandidateId(candidates[next].candidate_id);
    setCorrectionMode(false);
    setMessage(`Selected computer candidate ${candidates[next].candidate_id}.`);
  }
  async function save(outcome) {
    if (!selected || busy) return;
    if (outcome === "yes" && !candidateId) { setMessage("Click a magenta cross first."); return; }
    if (outcome === "no" && !correction) { setCorrectionMode(true); setMessage("Click the actual triangle tip in the magnified crop."); return; }
    const prior = selected.review?.review || defaultReview;
    const payload = {
      item_id: selected.item_id, expected_revision: revisionById.current[selected.item_id] ?? selected.review?.revision ?? 0,
      ...defaultReview, ...prior,
      triangle_outcome: outcome,
      triangle_candidate_id: outcome === "yes" ? candidateId : "",
      corrected_triangle_tip_px: outcome === "no" ? correction : null,
      candidate_filter_trace: {},
    };
    setBusy(true); setMessage("");
    try {
      const response = await fetch("/api/marker-diagnosis/reviews", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      const data = await response.json(); if (!response.ok) throw new Error(data.error || "Save failed");
      revisionById.current[selected.item_id] = data.revision;
      setItems((old) => old.map((item) => item.item_id === selected.item_id ? { ...item, review: data, history: [...item.history, data] } : item));
      setMessage(`Saved ${outcome === "yes" ? "Yes" : outcome === "no" ? "No" : "Unsure"} for ${selected.human.id}.`);
      setCorrectionMode(false); advance();
    } catch (error) { setMessage(`Save failed: ${error.message}`); } finally { setBusy(false); }
  }
  function pointerDown(event) { if (event.button !== 0) return; setDrag({ x: event.clientX, y: event.clientY, ox: pan.x, oy: pan.y }); event.currentTarget.setPointerCapture?.(event.pointerId); }
  function pointerMove(event) { if (!drag || !(event.buttons & 1)) return; setPan((old) => ({ ...old, x: drag.ox + event.clientX - drag.x, y: drag.oy + event.clientY - drag.y })); }
  if (!selected) return <section className="marker-diagnosis"><h1>Did the computer find this player's triangle?</h1><p>{message || "Loading annotated players and candidate locations…"}</p></section>;
  const currentStage = (candidate) => ["raw", "shape_scale", "stage_polygon", "nameplate_context"].filter((key) => candidate[key]);
  const confirmed = selected.review?.review?.triangle_candidate_id;
  return <section className="marker-diagnosis md-review">
    <header className="md-head"><div><h1>Did the computer find this player's triangle?</h1><p>Player {index + 1} of {players.length} · {selected.video_time_seconds}s · {selected.split === "historical_holdout" ? "previously examined frame" : "development frame"}</p></div><strong>{players.filter((item) => readDecision(item)).length}/{players.length} reviewed</strong></header>
    <nav className="md-review-nav"><button disabled={index <= 0} onClick={goBack}>← Previous player</button><span>{selected.human.id} · team {selected.human.team || "unknown"}</span><button disabled={index >= players.length - 1} onClick={() => choose(players[index + 1])}>Next player →</button></nav>
    <div className="md-review-grid">
      <section className="md-panel md-main-image"><h2>Magnified player crop</h2>
        <div ref={viewport} className={`md-large-crop ${correctionMode ? "md-marking" : ""}`} onClick={onCropClick} onPointerDown={onCropPointerDown} onPointerMove={onCropPointerMove} onPointerUp={onCropPointerEnd} onPointerCancel={onCropPointerEnd} onLostPointerCapture={onCropPointerEnd} onWheel={onCropWheel}>
          <svg viewBox={`${crop.x} ${crop.y} ${crop.w} ${crop.h}`} preserveAspectRatio="none" role="img" aria-label="Magnified crop with human annotation and computer candidates"><image href={selected.frame_url} width="1920" height="1080" preserveAspectRatio="none" />
            <circle className="md-human-center" cx={cx} cy={cy} r="13"><title>Human-marked player position</title></circle>
            {candidates.map((candidate) => <g key={candidate.candidate_id} className={`md-triangle-candidate ${candidateId === candidate.candidate_id ? "md-candidate-selected" : ""}`} onClick={(event) => { event.stopPropagation(); setCandidateId(candidate.candidate_id); setCorrectionMode(false); setMessage(`Selected computer candidate ${candidate.candidate_id}.`); }} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); setCandidateId(candidate.candidate_id); setCorrectionMode(false); } }} role="button" tabIndex="0" aria-label={`Select computer triangle candidate ${candidate.candidate_id}`}><path d={`M ${candidate.center_px[0]-2.5} ${candidate.center_px[1]-2.5} l 5 5 m -5 0 l 5 -5`} /><title>Computer candidate {candidate.candidate_id}</title></g>)}
            {correction && <g className="md-correction-mark"><path d={`M ${correction[0]-10} ${correction[1]-10} l 20 20 m -20 0 l 20 -20`} /><circle cx={correction[0]} cy={correction[1]} r="15" /></g>}
          </svg>
          <div className="md-image-legend"><span><i className="legend-human" /> Human annotation</span><span><i className="legend-candidate" /> Computer candidate</span>{correction && <span><i className="legend-correction" /> Your corrected tip</span>}</div>
        </div>
        <div className="md-crop-tools"><button onClick={() => setCropZoom((zoom) => Math.min(5, zoom * 1.25))}>Zoom +</button><button onClick={() => setCropZoom((zoom) => Math.max(1, zoom / 1.25))}>Zoom −</button><button onClick={() => { setCropZoom(1); setCropOffset({ x: 0, y: 0 }); }}>Center crop</button><button aria-label="Pan crop left" onClick={() => setCropOffset((offset) => ({ ...offset, x: offset.x - crop.w * .2 }))}>←</button><button aria-label="Pan crop right" onClick={() => setCropOffset((offset) => ({ ...offset, x: offset.x + crop.w * .2 }))}>→</button><button aria-label="Pan crop up" onClick={() => setCropOffset((offset) => ({ ...offset, y: offset.y - crop.h * .2 }))}>↑</button><button aria-label="Pan crop down" onClick={() => setCropOffset((offset) => ({ ...offset, y: offset.y + crop.h * .2 }))}>↓</button></div>
        <p className="md-help">The white circle is your existing player annotation. Magenta crosses are computer candidates. Drag or use the crop controls to pan; scroll to zoom. Choose No, then click the actual triangle tip to record its position.</p>
        <details className="md-map-details"><summary>Full frame and navigation</summary><div className="md-bar"><button onClick={() => setPan({ x: 0, y: 0, scale: 1 })}>Reset view</button><button onClick={() => setPan((v) => ({ ...v, scale: Math.min(5, v.scale * 1.25) }))}>Zoom +</button><button onClick={() => setPan((v) => ({ ...v, scale: Math.max(0.5, v.scale / 1.25) }))}>Zoom −</button><label><input type="checkbox" checked={layers.clean} onChange={(e) => setLayers({ ...layers, clean: e.target.checked })} /> Clean frame</label></div><div className="md-full-frame" onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={() => setDrag(null)} onPointerCancel={() => setDrag(null)}><div style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${pan.scale})` }}><img src={selected.frame_url} alt="Full source frame" /><svg viewBox="0 0 1920 1080">{!layers.clean && <><circle className="md-human-center" cx={cx} cy={cy} r="18" />{candidates.map((candidate) => <path key={candidate.candidate_id} className="md-map-cross" d={`M ${candidate.center_px[0]-8} ${candidate.center_px[1]-8} l 16 16 m -16 0 l 16 -16`} />)}</>}</svg></div></div></details>
      </section>
      <section className="md-panel md-answer-panel"><h2>Your answer</h2>
        <p className="md-question">Did the computer find this player's triangle?</p>
        {selected.review?.review?.triangle_outcome && <p className="md-existing-answer">Previous answer: <b>{selected.review.review.triangle_outcome.toUpperCase()}</b> · save again to revise.</p>}
        {candidateId && <p className="md-picked">Selected cross: <b>{candidateId}</b>{picked && <> · survived: {currentStage(picked).slice(1).map((value) => STAGES.find(([key]) => key === value)?.[1]).join(" → ") || "none after raw generation"}</>}</p>}
        {correctionMode && <p className="md-mark-instruction">Click the actual triangle tip in the large crop.</p>}
        {!candidateId && <p className="md-select-hint">Select a magenta cross in the crop, or use the cross buttons below. Then choose Yes.</p>}
        <button className="md-answer md-yes" disabled={busy || !candidateId} onClick={() => save("yes")}>Yes — this is the player's triangle</button>
        <div className="md-cross-nav"><button disabled={!candidates.length} onClick={() => stepCandidate(-1)}>Previous cross</button><span>{picked ? `Cross ${candidates.findIndex((item) => item.candidate_id === candidateId) + 1} of ${candidates.length}` : `${candidates.length} nearby crosses`}</span><button disabled={!candidates.length} onClick={() => stepCandidate(1)}>Next cross</button></div>
        <button className="md-answer md-no" disabled={busy} onClick={() => correction ? save("no") : (setCorrectionMode(true), setMessage("Click the actual triangle tip in the magnified crop."))}>No — none of these crosses is correct</button>
        <button className="md-answer md-unsure" disabled={busy} onClick={() => save("unsure")}>Unsure</button>
        {decision === "no" && !correctionMode && <button onClick={() => { setCorrectionMode(true); setMessage("Click the corrected triangle tip in the magnified crop."); }}>Adjust triangle-tip mark</button>}
        {correctionMode && <button onClick={() => { setCorrectionMode(false); setCorrection(null); }}>Cancel triangle-tip marking</button>}
        {message && <p className="md-status" role="status">{message}</p>}
        {confirmed && <p className="md-filter-result">Confirmed candidate: {confirmed}. {selected.review.review.candidate_filter_trace && Object.entries(selected.review.review.candidate_filter_trace).map(([key, passed]) => <span key={key}>{STAGES.find(([stageKey]) => stageKey === key)?.[1]}: {passed ? "kept" : "discarded"}. </span>)}</p>}
        <details className="md-review-history"><summary>Saved revisions ({selected.history.length})</summary>{selected.history.map((revision) => <p key={revision.revision}>Revision {revision.revision}: {revision.review.triangle_outcome || "existing cue review"}{revision.review.triangle_candidate_id ? ` · ${revision.review.triangle_candidate_id}` : ""}{revision.review.corrected_triangle_tip_px ? ` · corrected tip ${revision.review.corrected_triangle_tip_px.join(", ")}` : ""}</p>)}</details>
        <details className="md-technical"><summary>Optional technical details</summary><label>Show candidate stage <select value={stage} onChange={(event) => setStage(event.target.value)}>{STAGES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label><p>{frame ? `${candidates.length} candidates near the human mark at this stage.` : "Candidate artifact unavailable."}</p><p className="md-help">Raw computer-generated locations are shown by default. Later stages are available here. A filter status is an automatic replay of this saved experiment.</p>{picked && <p>{picked.candidate_id}: {STAGES.map(([key, label]) => `${label}: ${key === "raw" || picked[key] ? "passed" : "discarded"}`).join(" · ")}</p>}</details>
      </section>
    </div>
  </section>;
}
