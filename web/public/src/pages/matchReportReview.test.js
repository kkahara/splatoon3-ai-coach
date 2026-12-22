import assert from "node:assert/strict";
import test from "node:test";

import {
  emptyOutcome,
  extractLimitationCode,
  isMatchV2,
  matchReportDisplay,
  matchSharePreview,
  showMatchReport,
  showMatchReportUnavailable,
  showUnitResult,
} from "./matchReportReview.js";

function report(update = {}) {
  return {
    report_schema_version: "m4d-1",
    match_summary: "Hold mid and rotate with the gauge.",
    key_moments: [
      {
        text: "You contested the zone alone.",
        role: "observation",
        evidence_aliases: ["evt.death.1"],
      },
    ],
    strengths: [
      {
        text: "You checked the map before pushing.",
        role: "interpretation",
        evidence_aliases: ["map.ink.2"],
      },
    ],
    improvement_opportunity: {
      text: "Wait for a teammate before the next entry.",
      role: "interpretation",
      evidence_aliases: ["evt.death.1"],
    },
    supporting_evidence: ["evt.death.1", "map.ink.2"],
    next_match_advice: ["Enter with a teammate when the zone flips."],
    knowledge_ids: ["k1"],
    knowledge_grounding: "accepted",
    limitations: ["Special activation is not observed."],
    lens: "holistic",
    ...update,
  };
}

test("null or missing pipeline is treated as unit_v1", () => {
  for (const view of [
    { status: "complete", outcome: "coached", result: { moments: [{}] } },
    {
      status: "complete",
      outcome: "coached",
      coaching_pipeline: null,
      result: { moments: [{}] },
    },
    {
      status: "complete",
      outcome: "coached",
      coaching_pipeline: "unit_v1",
      result: { moments: [{}] },
    },
  ]) {
    assert.equal(isMatchV2(view), false);
    assert.equal(showUnitResult(view), true);
    assert.equal(showMatchReport(view), false);
    assert.equal(showMatchReportUnavailable(view), false);
  }
});

test("key moment media flags pass through display shaping", () => {
  const display = matchReportDisplay(
    report({
      key_moments: [
        {
          text: "You contested the zone alone.",
          role: "observation",
          frame: true,
          clip: true,
          video_time: 42.5,
        },
        {
          text: "Prose only moment.",
          role: "interpretation",
        },
      ],
    }),
  );
  assert.equal(display.keyMoments.length, 2);
  assert.equal(display.keyMoments[0].frame, true);
  assert.equal(display.keyMoments[0].clip, true);
  assert.equal(display.keyMoments[0].video_time, 42.5);
  assert.equal(display.keyMoments[1].frame, false);
  assert.equal(display.keyMoments[1].clip, false);
  assert.equal(display.keyMoments[1].video_time, null);
});

test("match_v2 with a report uses the match path, not unit Result", () => {
  const view = {
    status: "complete",
    outcome: "coached",
    coaching_pipeline: "match_v2",
    result: null,
    match_report: report(),
  };
  assert.equal(isMatchV2(view), true);
  assert.equal(showUnitResult(view), false);
  assert.equal(showMatchReport(view), true);
  assert.equal(showMatchReportUnavailable(view), false);
});

test("match_v2 with a missing report shows the dedicated unavailable gate", () => {
  const view = {
    status: "complete",
    outcome: "coached",
    coaching_pipeline: "match_v2",
    result: null,
    match_report: null,
  };
  assert.equal(showMatchReport(view), false);
  assert.equal(showMatchReportUnavailable(view), true);
  assert.equal(showUnitResult(view), false);
  assert.equal(emptyOutcome(view), false);
});

test("v1 soft-empty outcomes still suppress the unit Result", () => {
  for (const outcome of ["no_deaths", "no_moments"]) {
    const view = { status: "complete", outcome, coaching_pipeline: "unit_v1" };
    assert.equal(emptyOutcome(view), true);
    assert.equal(showUnitResult(view), false);
  }
});

test("display omits aliases, supporting evidence, and empty sections", () => {
  const display = matchReportDisplay(
    report({
      strengths: [],
      improvement_opportunity: null,
      next_match_advice: [],
      limitations: [],
      supporting_evidence: ["should.not.appear"],
    }),
  );
  assert.equal(display.summary, "Hold mid and rotate with the gauge.");
  assert.equal(display.keyMoments.length, 1);
  assert.deepEqual(display.keyMoments[0], {
    text: "You contested the zone alone.",
    role: "observation",
    frame: false,
    clip: false,
    video_time: null,
  });
  assert.equal(display.strengths.length, 0);
  assert.equal(display.improvement, null);
  assert.equal(display.advice.length, 0);
  assert.equal(display.limitations.length, 0);
  assert.equal("supporting_evidence" in display, false);
  assert.equal("evidence_aliases" in display.keyMoments[0], false);
  const serialized = JSON.stringify(display);
  assert.equal(serialized.includes("evt.death.1"), false);
  assert.equal(serialized.includes("should.not.appear"), false);
  assert.equal(serialized.includes("knowledge"), false);
  assert.equal(serialized.includes("holistic"), false);
});

test("extractLimitationCode handles bare and prefixed shapes", () => {
  assert.equal(extractLimitationCode("match_result_unavailable"), "match_result_unavailable");
  assert.equal(
    extractLimitationCode("match_result_unavailable: timer never zero"),
    "match_result_unavailable",
  );
  assert.equal(extractLimitationCode("phases_unavailable - missing"), "phases_unavailable");
  assert.equal(extractLimitationCode("unknown_snake_code"), "unknown_snake_code");
  assert.equal(extractLimitationCode("Open prose."), null);
});

test("display withholds E# prose and maps limitation codes", () => {
  const t = (key) =>
    key === "review.limit.match_result_unavailable"
      ? "The match result is not available from this recording."
      : key === "review.limit.generic"
        ? "Some evidence for this match was unavailable."
        : key === "review.limit.phases_unavailable"
          ? "Match phase breakdown is not available for this review."
          : key;
  const display = matchReportDisplay(
    report({
      match_summary: "Hold after E20.",
      key_moments: [
        { text: "Clean moment.", role: "observation", evidence_aliases: ["E1"] },
        { text: "Then E298 flipped.", role: "interpretation", evidence_aliases: ["E298"] },
      ],
      strengths: [{ text: "Also E3 here.", role: "observation", evidence_aliases: ["E3"] }],
      improvement_opportunity: {
        text: "Wait for E1.",
        role: "interpretation",
        evidence_aliases: ["E1"],
      },
      next_match_advice: ["Enter together.", "Review E4 later."],
      limitations: [
        "match_result_unavailable",
        "unknown_snake_code",
        "Open prose.",
        "phases_unavailable: builder skipped",
      ],
    }),
    t,
  );
  assert.equal(display.summary, "");
  assert.deepEqual(display.keyMoments, [
    {
      text: "Clean moment.",
      role: "observation",
      frame: false,
      clip: false,
      video_time: null,
    },
  ]);
  assert.equal(display.strengths.length, 0);
  assert.equal(display.improvement, null);
  assert.deepEqual(display.advice, ["Enter together."]);
  assert.deepEqual(display.limitations, [
    "The match result is not available from this recording.",
    "Some evidence for this match was unavailable.",
    "Match phase breakdown is not available for this review.",
  ]);
  const serialized = JSON.stringify(display);
  assert.equal(serialized.includes("E20"), false);
  assert.equal(serialized.includes("E298"), false);
  assert.equal(serialized.includes("match_result_unavailable"), false);
  assert.equal(serialized.includes("builder skipped"), false);
  assert.equal(serialized.includes("Open prose"), false);
});

test("raw limitation codes and freeform diagnostics are omitted without t", () => {
  const display = matchReportDisplay(
    report({
      limitations: ["match_result_unavailable", "Open prose.", "code_with_note: detail"],
    }),
  );
  assert.deepEqual(display.limitations, []);
});

test("English limitation templates remap through i18n when t is provided", () => {
  const t = (key) =>
    key === "review.limit.match_result_unavailable"
      ? "この録画からは試合結果を確認できません。"
      : key === "review.limit.phases_unavailable"
        ? "このレビューでは試合の流れの区切りを使えません。"
        : key;
  const display = matchReportDisplay(
    report({
      limitations: [
        "The match result is not available from this recording.",
        "Match phase breakdown is not available for this review.",
        "Open prose stays.",
        "match_result_unavailable: diagnostic",
      ],
      prose_shows_english_original: true,
    }),
    t,
  );
  assert.deepEqual(display.limitations, [
    "この録画からは試合結果を確認できません。",
    "このレビューでは試合の流れの区切りを使えません。",
  ]);
  assert.equal(display.proseShowsEnglishOriginal, true);
});

test("summary remains when other lists are empty", () => {
  const display = matchReportDisplay(
    report({
      key_moments: [],
      strengths: [],
      improvement_opportunity: null,
      next_match_advice: [],
      limitations: [],
      supporting_evidence: [],
    }),
  );
  assert.equal(display.summary, "Hold mid and rotate with the gauge.");
  assert.equal(display.keyMoments.length, 0);
  assert.equal(display.improvement, null);
});

test("null improvement opportunity is omitted from display", () => {
  const display = matchReportDisplay(report({ improvement_opportunity: null }));
  assert.equal(display.improvement, null);
});

test("share preview uses the summary, then match-coaching copy", () => {
  const t = (key) => (key === "share.match_coaching" ? "Match coaching review." : key);
  assert.equal(matchSharePreview("  Summary line.  ", t), "Summary line.");
  assert.equal(matchSharePreview("", t), "Match coaching review.");
  assert.equal(matchSharePreview(null, t), "Match coaching review.");
  assert.equal(matchSharePreview("Hold after E20.", t), "Match coaching review.");
});

test("english original flag passes through display for 原文（英語） chrome", () => {
  const t = (key) =>
    key === "review.english_original"
      ? "原文（英語）"
      : key === "review.limit.match_result_unavailable"
        ? "この録画からは試合結果を確認できません。"
        : key;
  const display = matchReportDisplay(
    report({
      match_summary: "Hold mid.",
      limitations: ["match_result_unavailable: diagnostic note"],
      prose_shows_english_original: true,
    }),
    t,
  );
  assert.equal(display.proseShowsEnglishOriginal, true);
  assert.deepEqual(display.limitations, ["この録画からは試合結果を確認できません。"]);
  assert.equal(JSON.stringify(display).includes("diagnostic"), false);
});
