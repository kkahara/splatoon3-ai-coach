import test, { afterEach } from "node:test";
import assert from "node:assert/strict";
import { buildSync } from "esbuild";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";
import React from "react";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://localhost/" });
Object.assign(globalThis, { window: dom.window, document: dom.window.document, HTMLElement: dom.window.HTMLElement, Node: dom.window.Node, requestAnimationFrame: (fn) => setTimeout(fn, 0), IS_REACT_ACT_ENVIRONMENT: true });
Object.defineProperty(globalThis, "navigator", { configurable: true, value: dom.window.navigator });
const { cleanup, render, screen, waitFor, fireEvent } = await import("@testing-library/react");
const { default: userEvent } = await import("@testing-library/user-event");
const built = buildSync({ entryPoints: [fileURLToPath(new URL("./pages/MarkerDiagnosis.jsx", import.meta.url))], bundle: true, write: false, platform: "node", format: "cjs", packages: "external", jsx: "automatic", loader: { ".css": "empty" } });
const loaded = { exports: {} };
new Function("require", "module", "exports", built.outputFiles[0].text)(createRequire(import.meta.url), loaded, loaded.exports);
const { MarkerDiagnosisPage } = loaded.exports;
const candidates = [
  { candidate_id: "t001", center_px: [205, 100], raw: true, shape_scale: true, stage_polygon: false, nameplate_context: false },
  { candidate_id: "t002", center_px: [212, 105], raw: true, shape_scale: true, stage_polygon: true, nameplate_context: true },
];
const fixture = (id, x, review = null) => ({ item_id: `f:player:${id}`, kind: "player", category: "missed", frame_id: "f", frame_url: "/frame", video_time_seconds: 120, split: "development", center_px: [x, 100], human: { id, team: "orange" }, all_proposals: [], annotation_history: [], history: review ? [review] : [], review, automatic_label: "geometric result only" });
let rows, saves;
function setupFetch() {
  saves = [];
  globalThis.fetch = async (url, init) => {
    if (url.endsWith("triangle-recovery")) return { ok: true, json: async () => ({ frames: [{ frame_id: "f", candidates, scores: { raw: { candidate_count: 2 }, shape_scale: { candidate_count: 2 }, stage_polygon: { candidate_count: 1 }, nameplate_context: { candidate_count: 1 } } }] }) };
    if (!init) return { ok: true, json: async () => ({ items: rows }) };
    const data = JSON.parse(init.body);
    if (data.triangle_outcome === "yes") {
      const candidate = candidates.find((entry) => entry.candidate_id === data.triangle_candidate_id);
      data.candidate_filter_trace = { shape_scale: candidate.shape_scale, stage_polygon: candidate.stage_polygon, nameplate_context: candidate.nameplate_context };
    }
    saves.push(data);
    const revision = { revision: data.expected_revision + 1, saved_at_utc: "now", review: data };
    rows = rows.map((row) => row.item_id === data.item_id ? { ...row, review: revision, history: [...row.history, revision] } : row);
    return { ok: true, json: async () => revision };
  };
}
afterEach(() => cleanup());

test("candidate confirmation saves identity, preserves cue reviews, reports filters, and advances/revises", async () => {
  const prior = { revision: 2, review: { cues: { nameplate: "visible", triangle: "visible", weapon: "partial", team_color: "visible" }, name_readability: "readable", primary_failure: "uncertain", secondary_failures: [], note: "existing cue review" } };
  rows = [fixture("human-1", 200, prior), fixture("human-2", 600)]; setupFetch();
  const user = userEvent.setup(); render(React.createElement(MarkerDiagnosisPage));
  await screen.findByText(/Player 1 of 2/);
  assert.match(document.querySelector(".md-large-crop svg").getAttribute("aria-label"), /human annotation/i);
  assert.equal(document.querySelectorAll(".md-triangle-candidate").length, 2);
  assert.equal(document.querySelector(".md-triangle-candidate circle"), null, "crosses must not have an invisible oversized hit circle");
  const yesButton = screen.getByRole("button", { name: "Yes — this is the player's triangle" });
  assert.equal(yesButton.disabled, true);
  let pointerCaptures = 0;
  Object.defineProperties(document.querySelector(".md-large-crop"), { setPointerCapture: { value: () => { pointerCaptures += 1; } } });
  await user.click(screen.getByRole("button", { name: /computer triangle candidate t001/i }));
  assert.equal(pointerCaptures, 0, "candidate selection must not be captured as a pan gesture");
  assert.equal(yesButton.disabled, false);
  await user.click(screen.getByRole("button", { name: "Next cross" }));
  assert.match(document.querySelector(".md-picked").textContent, /t002/);
  await user.click(screen.getByRole("button", { name: "Previous cross" }));
  assert.match(document.querySelector(".md-picked").textContent, /t001/);
  await user.click(yesButton);
  await screen.findByText(/Player 2 of 2/);
  assert.equal(saves[0].triangle_candidate_id, "t001");
  assert.equal(saves[0].cues.weapon, "partial");
  assert.equal(saves[0].note, "existing cue review");
  assert.equal(saves[0].candidate_filter_trace.stage_polygon, false);
  await user.click(screen.getByRole("button", { name: /Previous player/ }));
  await screen.findByText(/Player 1 of 2/);
  assert.match(document.querySelector(".md-existing-answer").textContent, /Previous answer: YES/);
  await user.click(screen.getByText("Optional technical details"));
  assert.ok(screen.getByText(/Show candidate stage/));
  await user.click(screen.getByRole("button", { name: "Unsure" }));
  await screen.findByText(/Player 2 of 2/);
});

test("No requires and saves a clicked correction; Unsure saves and navigation works", async () => {
  rows = [fixture("human-1", 200), fixture("human-2", 600)]; setupFetch();
  const user = userEvent.setup(); render(React.createElement(MarkerDiagnosisPage));
  await screen.findByText(/Player 1 of 2/);
  await user.click(screen.getByRole("button", { name: "No — none of these crosses is correct" }));
  assert.equal(screen.getAllByText(/Click the actual triangle tip/).length, 2);
  const crop = document.querySelector(".md-large-crop");
  const cropSvg = document.querySelector(".md-large-crop svg");
  Object.defineProperties(crop, { getBoundingClientRect: { value: () => ({ left: 0, top: 0, width: 320, height: 240 }) } });
  Object.defineProperties(cropSvg, {
    getScreenCTM: { value: () => ({ inverse: () => ({ dx: 30, dy: -20 }) }) },
    createSVGPoint: { value: () => ({ matrixTransform(matrix) { return { x: this.x + matrix.dx, y: this.y + matrix.dy }; } }) },
  });
  fireEvent.click(cropSvg, { clientX: 160, clientY: 130 });
  await user.click(screen.getByRole("button", { name: "No — none of these crosses is correct" }));
  await screen.findByText(/Player 2 of 2/);
  assert.equal(saves[0].triangle_outcome, "no");
  assert.ok(Math.abs(saves[0].corrected_triangle_tip_px[0] - 190) < 1);
  assert.ok(Math.abs(saves[0].corrected_triangle_tip_px[1] - 110) < 1);
  await user.click(screen.getByRole("button", { name: "Unsure" }));
  await waitFor(() => assert.equal(saves.length, 2));
  assert.equal(saves[1].triangle_outcome, "unsure");
  await user.click(screen.getByRole("button", { name: /Previous player/ }));
  assert.match(document.querySelector(".md-existing-answer").textContent, /Previous answer: NO/);
});

test("full-frame pan and zoom remain available in optional details", async () => {
  rows = [fixture("human-1", 200)]; setupFetch(); const user = userEvent.setup(); render(React.createElement(MarkerDiagnosisPage));
  await screen.findByText(/Player 1 of 1/); await user.click(screen.getByText("Full frame and navigation"));
  const full = document.querySelector(".md-full-frame"); Object.defineProperties(full, { setPointerCapture: { value: () => {} } });
  const initial = document.querySelector(".md-full-frame>div").style.transform;
  await user.click(document.querySelectorAll(".md-map-details button")[1]);
  assert.notEqual(document.querySelector(".md-full-frame>div").style.transform, initial);
  const fullBeforePan = document.querySelector(".md-full-frame>div").style.transform;
  fireEvent.pointerDown(full, { button: 0, buttons: 1, clientX: 50, clientY: 50, pointerId: 1 });
  fireEvent.pointerMove(full, { buttons: 1, clientX: 70, clientY: 80, pointerId: 1 });
  assert.notEqual(document.querySelector(".md-full-frame>div").style.transform, fullBeforePan);
  fireEvent.pointerUp(full, { buttons: 0, clientX: 70, clientY: 80, pointerId: 1 });
  const cropInitial = document.querySelector(".md-large-crop svg").getAttribute("viewBox");
  await user.click(screen.getAllByRole("button", { name: "Zoom +" })[0]);
  assert.notEqual(document.querySelector(".md-large-crop svg").getAttribute("viewBox"), cropInitial);
  const zoomedCrop = document.querySelector(".md-large-crop svg").getAttribute("viewBox");
  await user.click(screen.getByRole("button", { name: "Pan crop right" }));
  assert.notEqual(document.querySelector(".md-large-crop svg").getAttribute("viewBox"), zoomedCrop);
  const cropBox = document.querySelector(".md-large-crop");
  Object.defineProperties(cropBox, { setPointerCapture: { value: () => {} }, getBoundingClientRect: { value: () => ({ left: 0, top: 0, width: 320, height: 240 }) } });
  const beforeDrag = document.querySelector(".md-large-crop svg").getAttribute("viewBox");
  fireEvent.pointerDown(cropBox, { button: 0, buttons: 1, clientX: 100, clientY: 100, pointerId: 2 });
  fireEvent.pointerMove(cropBox, { buttons: 1, clientX: 120, clientY: 110, pointerId: 2 });
  fireEvent.pointerUp(cropBox, { buttons: 0, clientX: 120, clientY: 110, pointerId: 2 });
  assert.notEqual(document.querySelector(".md-large-crop svg").getAttribute("viewBox"), beforeDrag);
});
