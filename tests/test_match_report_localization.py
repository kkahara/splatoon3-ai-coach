"""Match report-body localization: faithfulness, cache, English fallback."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from unittest.mock import patch

from public_site.match_localize import (
    apply_match_localized_cache,
    extract_match_localized_cache,
    last_match_translation_diagnostics,
    localize_public_match_report,
    match_cache_path,
)
from public_site.match_report_public import project_public_match_report
from public_site.models import PublicMatchReport, PublicMatchReportItem

from splatoon3_ai_coach.coach.localization_ja import rules_identity
from splatoon3_ai_coach.coach.match_context import EvidenceRef, MatchCoachingContext
from splatoon3_ai_coach.coach.match_report import (
    validate_match_coaching_report_for_publication,
)


class _Translator:
    """Fake localization LLM: counts calls, can fail on chosen paragraphs."""

    def __init__(self, fail: set[str] | None = None) -> None:
        self.fail = fail or set()
        self.calls: list[str] = []
        self._lock = threading.Lock()

    def __call__(self, text: str, locale: str = "ja") -> str:
        with self._lock:
            self.calls.append(text)
        if text in self.fail:
            raise RuntimeError("provider unavailable")
        if locale == "ja":
            return f"（訳）{text}"
        return f"[{locale}] {text}"


class _CausalTranslator(_Translator):
    def __call__(self, text: str, locale: str = "ja") -> str:
        super().__call__(text, locale)
        return f"マップを見なかったことがデスの原因です。{text}"


def _report(**updates: object) -> PublicMatchReport:
    base = PublicMatchReport(
        match_summary="Hold mid and rotate with the gauge.",
        key_moments=[
            PublicMatchReportItem(
                text="You contested the zone alone.",
                role="observation",
            )
        ],
        strengths=[
            PublicMatchReportItem(
                text="You checked the map before pushing.",
                role="interpretation",
            )
        ],
        improvement_opportunity=PublicMatchReportItem(
            text="Wait for a teammate before the next entry.",
            role="interpretation",
        ),
        next_match_advice=["Enter with a teammate when the zone flips."],
        limitations=[
            "The match result is not available from this recording.",
            "Special activation is not observed.",
        ],
    )
    return base.model_copy(update=updates)


def test_english_is_returned_unchanged_without_translation(tmp_path: Path) -> None:
    translator = _Translator()
    english = _report()
    assert localize_public_match_report(english, "en", tmp_path, translator) is english
    assert translator.calls == []
    assert not match_cache_path(tmp_path).exists()


def test_rejected_claims_never_reach_localization(tmp_path: Path) -> None:
    rejected = "Do not translate this unsupported claim."
    context = MatchCoachingContext(
        analysis_id="localization-partial",
        battle_mode_id="rainmaker",
        stage_id="stage-a",
        game_flow_sha256="abc",
        match={},
        evidence=[
            EvidenceRef(
                alias="E1",
                source="segment",
                track="player_lifecycle",
                event_keys=["event:E1"],
            )
        ],
    )
    raw = json.dumps(
        {
            "report_schema_version": "m4d-1",
            "match_summary": "Keep the supported claim.",
            "key_moments": [
                {
                    "text": rejected,
                    "role": "observation",
                    "evidence_aliases": ["E9"],
                }
            ],
            "strengths": [],
            "improvement_opportunity": None,
            "supporting_evidence": ["E1"],
            "next_match_advice": [],
            "knowledge_ids": [],
            "knowledge_grounding": "none",
            "limitations": [],
            "lens": "holistic",
        }
    )

    normalized = validate_match_coaching_report_for_publication(raw, context)

    assert normalized.outcome == "report_partial"
    assert normalized.report is not None
    english = project_public_match_report(normalized.report, "en")
    translator = _Translator()
    localized = localize_public_match_report(english, "ja", tmp_path, translator)
    assert rejected not in translator.calls
    assert rejected not in localized.model_dump_json()


def test_japanese_view_translates_and_reuses_the_sidecar(tmp_path: Path) -> None:
    translator = _Translator()
    english = _report()
    first = localize_public_match_report(english, "ja", tmp_path, translator)
    second = localize_public_match_report(english, "ja", tmp_path, translator)
    assert first.match_summary == "（訳）Hold mid and rotate with the gauge."
    assert first.key_moments[0].text == "（訳）You contested the zone alone."
    assert first.strengths[0].text == "（訳）You checked the map before pushing."
    assert (
        first.improvement_opportunity is not None
        and first.improvement_opportunity.text
        == "（訳）Wait for a teammate before the next entry."
    )
    assert first.next_match_advice == [
        "（訳）Enter with a teammate when the zone flips."
    ]
    # Known limitation copy stays deterministic; freeform diagnostics are omitted.
    assert first.limitations == ["この録画からは試合結果を確認できません。"]
    assert first.prose_shows_english_original is False
    assert second == first
    assert (
        "The match result is not available from this recording."
        not in translator.calls
    )
    assert "Special activation is not observed." not in translator.calls
    assert match_cache_path(tmp_path).is_file()
    cached = json.loads(match_cache_path(tmp_path).read_text(encoding="utf-8"))
    assert cached["kind"] == "derived_translation_cache"
    assert cached["source"] == "canonical English match report"
    assert cached["rules"] == rules_identity()
    assert set(translator.calls) == {
        "Hold mid and rotate with the gauge.",
        "You contested the zone alone.",
        "You checked the map before pushing.",
        "Wait for a teammate before the next entry.",
        "Enter with a teammate when the zone flips.",
    }
    assert len(translator.calls) == 5


def test_english_public_report_object_unchanged_after_japanese_view(
    tmp_path: Path,
) -> None:
    english = _report()
    before = english.model_dump(mode="json")
    localize_public_match_report(english, "ja", tmp_path, _Translator())
    assert english.model_dump(mode="json") == before


def test_roles_lens_and_schema_stay_english(tmp_path: Path) -> None:
    english = _report()
    japanese = localize_public_match_report(english, "ja", tmp_path, _Translator())
    assert japanese.report_schema_version == "m4d-1"
    assert japanese.lens == "holistic"
    assert japanese.key_moments[0].role == "observation"
    assert japanese.strengths[0].role == "interpretation"
    assert "evidence_aliases" not in japanese.model_dump()
    assert "supporting_evidence" not in japanese.model_dump()
    assert "knowledge_ids" not in japanese.model_dump()


def test_numbers_in_prose_are_preserved(tmp_path: Path) -> None:
    english = _report(
        match_summary="At 2:15 you held with 3 teammates alive.",
        next_match_advice=["Push together after the 40 count swing."],
    )
    japanese = localize_public_match_report(english, "ja", tmp_path, _Translator())
    assert "2:15" in japanese.match_summary
    assert "3" in japanese.match_summary
    assert "40" in japanese.next_match_advice[0]


def test_one_failed_translation_leaves_the_rest_localized(tmp_path: Path) -> None:
    english = _report(
        match_summary="Paragraph one.",
        key_moments=[
            PublicMatchReportItem(text="Paragraph two.", role="observation")
        ],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    translator = _Translator(fail={"Paragraph two."})
    japanese = localize_public_match_report(english, "ja", tmp_path, translator)
    assert japanese.match_summary == "（訳）Paragraph one."
    assert japanese.key_moments[0].text == "Paragraph two."
    assert japanese.prose_shows_english_original is True
    diagnostics = last_match_translation_diagnostics()
    assert diagnostics.provider_failures == ["Paragraph two."]
    assert diagnostics.faithfulness_rejections == []
    cached = json.loads(match_cache_path(tmp_path).read_text(encoding="utf-8"))
    stored = [entry["en"] for entry in cached["entries"].values()]
    assert stored == ["Paragraph one."]


def test_translation_that_adds_a_claim_stays_japanese(tmp_path: Path) -> None:
    english = _report(
        match_summary="You had low ink at death.",
        key_moments=[],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    translator = _CausalTranslator()
    japanese = localize_public_match_report(english, "ja", tmp_path, translator)
    assert japanese.match_summary == (
        "マップを見なかったことがデスの原因です。You had low ink at death."
    )
    assert japanese.prose_shows_english_original is False
    diagnostics = last_match_translation_diagnostics()
    assert diagnostics.provider_failures == []
    assert diagnostics.faithfulness_rejections == ["You had low ink at death."]
    cached = json.loads(match_cache_path(tmp_path).read_text(encoding="utf-8"))
    stored = [entry["ja"] for entry in cached["entries"].values()]
    assert stored == [japanese.match_summary]
    again = localize_public_match_report(english, "ja", tmp_path, translator)
    assert again.match_summary == japanese.match_summary
    assert translator.calls == ["You had low ink at death."]


def test_empty_summary_is_not_sent_to_translator(tmp_path: Path) -> None:
    english = _report(match_summary="")
    translator = _Translator()
    japanese = localize_public_match_report(english, "ja", tmp_path, translator)
    assert japanese.match_summary == ""
    assert "" not in translator.calls
    assert all(call for call in translator.calls)


def test_cache_apply_and_extract_round_trip(tmp_path: Path) -> None:
    english = _report(
        strengths=[],
        improvement_opportunity=None,
        limitations=["The match result is not available from this recording."],
    )
    localized = localize_public_match_report(english, "ja", tmp_path, _Translator())
    fragment = extract_match_localized_cache(english, localized, "ja")
    entries = fragment["entries"]
    assert isinstance(entries, dict)
    # Deterministic limitation copy is not stored as an LLM cache entry.
    assert all(
        value["en"] != "The match result is not available from this recording."
        for value in entries.values()
    )
    assert fragment["rules"] == rules_identity()
    again = apply_match_localized_cache(english, fragment, "ja")
    assert again.match_summary == localized.match_summary
    assert again.key_moments[0].text == localized.key_moments[0].text
    assert again.limitations == [
        "この録画からは試合結果を確認できません。"
    ]


def test_seed_cache_avoids_translator_without_disk(tmp_path: Path) -> None:
    english = _report(
        key_moments=[],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    first = localize_public_match_report(english, "ja", tmp_path, _Translator())
    fragment = extract_match_localized_cache(english, first, "ja")
    entries = fragment["entries"]
    assert isinstance(entries, dict)
    translator = _Translator()
    second = localize_public_match_report(
        english,
        "ja",
        None,
        translator,
        seed_cache=entries,
    )
    assert second.match_summary == first.match_summary
    assert translator.calls == []


def test_identical_rules_reuse_cached_translations(tmp_path: Path) -> None:
    english = _report(
        key_moments=[],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    first_translator = _Translator()
    first = localize_public_match_report(english, "ja", tmp_path, first_translator)
    second_translator = _Translator()
    second = localize_public_match_report(english, "ja", tmp_path, second_translator)
    assert second.match_summary == first.match_summary
    assert second_translator.calls == []


def test_glossary_version_change_invalidates_cache(tmp_path: Path) -> None:
    english = _report(
        key_moments=[],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    localize_public_match_report(english, "ja", tmp_path, _Translator())
    translator = _Translator()
    with patch(
        "public_site.match_localize._ja_rules_identity",
        return_value="guide=ja-guide-1|glossary=ja-glossary-999|prompt=ja-prompt-1",
    ):
        again = localize_public_match_report(english, "ja", tmp_path, translator)
    assert translator.calls == ["Hold mid and rotate with the gauge."]
    assert again.match_summary == "（訳）Hold mid and rotate with the gauge."


def test_guide_or_prompt_version_change_invalidates_cache(tmp_path: Path) -> None:
    english = _report(
        key_moments=[],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    localize_public_match_report(english, "ja", tmp_path, _Translator())
    for bumped in (
        "guide=ja-guide-999|glossary=ja-glossary-1|prompt=ja-prompt-1",
        "guide=ja-guide-1|glossary=ja-glossary-1|prompt=ja-prompt-999",
    ):
        translator = _Translator()
        with patch(
            "public_site.match_localize._ja_rules_identity",
            return_value=bumped,
        ):
            localize_public_match_report(english, "ja", tmp_path, translator)
        assert translator.calls == ["Hold mid and rotate with the gauge."]


def test_stale_pg_cache_rules_are_ignored() -> None:
    english = _report(
        key_moments=[],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    stale = {
        "rules": "guide=old|glossary=old|prompt=old",
        "entries": {
            "deadbeef": {
                "en": "Hold mid and rotate with the gauge.",
                "ja": "古い訳",
            }
        },
    }
    applied = apply_match_localized_cache(english, stale, "ja")
    assert applied.match_summary == english.match_summary
    assert applied.prose_shows_english_original is True


def test_unavailable_translator_marks_english_original(tmp_path: Path) -> None:
    english = _report(
        key_moments=[],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=["The match result is not available from this recording."],
    )
    stuck = localize_public_match_report(english, "ja", tmp_path, None)
    assert stuck.match_summary == english.match_summary
    assert stuck.prose_shows_english_original is True
    assert stuck.limitations == ["この録画からは試合結果を確認できません。"]
    diagnostics = last_match_translation_diagnostics()
    assert english.match_summary in diagnostics.provider_failures


class _BatchTranslator:
    """Fake batch translator recording requested BatchTranslationItem lists."""

    def __init__(
        self,
        *,
        fail_whole: bool = False,
        drop_ids: set[str] | None = None,
        invalid_ids: set[str] | None = None,
        causal_ids: set[str] | None = None,
        delay: threading.Event | None = None,
        started: threading.Event | None = None,
    ) -> None:
        self.fail_whole = fail_whole
        self.drop_ids = drop_ids or set()
        self.invalid_ids = invalid_ids or set()
        self.causal_ids = causal_ids or set()
        self.delay = delay
        self.started = started
        self.calls: list[list[tuple[str, str, str | None]]] = []
        self._lock = threading.Lock()

    def __call__(self, items, locale: str):
        from splatoon3_ai_coach.coach.translation import BatchTranslationResult

        with self._lock:
            self.calls.append([(item.id, item.text, item.role) for item in items])
        if self.started is not None:
            self.started.set()
        if self.delay is not None:
            self.delay.wait(timeout=5)
        if self.fail_whole:
            raise RuntimeError("batch provider failure")
        translations: dict[str, str] = {}
        missing: list[str] = []
        invalid: list[str] = []
        for item in items:
            if item.id in self.drop_ids:
                missing.append(item.id)
                continue
            if item.id in self.invalid_ids:
                invalid.append(item.id)
                continue
            if item.id in self.causal_ids:
                translations[item.id] = (
                    f"マップを見なかったことがデスの原因です。{item.text}"
                )
                continue
            translations[item.id] = f"（一括）{item.text}"
        return BatchTranslationResult(
            translations=translations,
            missing_ids=missing,
            invalid_ids=invalid,
            unexpected_ids=[],
        )


def test_batch_sends_semantic_ids_roles_once_and_caches_per_string(
    tmp_path: Path,
) -> None:
    english = PublicMatchReport(
        match_summary="Summary line.",
        key_moments=[
            PublicMatchReportItem(text="Moment one.", role="observation"),
            PublicMatchReportItem(text="   ", role="interpretation"),
        ],
        strengths=[PublicMatchReportItem(text="Strength one.", role="interpretation")],
        improvement_opportunity=PublicMatchReportItem(
            text="Improve one.", role="interpretation"
        ),
        next_match_advice=["Advice one."],
        limitations=[],
    )
    single = _Translator()
    batch = _BatchTranslator()
    first = localize_public_match_report(
        english, "ja", tmp_path, single, batch_translator=batch
    )
    assert single.calls == []
    assert len(batch.calls) == 1
    assert batch.calls[0] == [
        ("match_summary", "Summary line.", "summary"),
        ("key_moment_0", "Moment one.", "observation"),
        ("strength_0", "Strength one.", "interpretation"),
        ("improvement_opportunity", "Improve one.", "interpretation"),
        ("next_advice_0", "Advice one.", "advice"),
    ]
    assert first.match_summary == "（一括）Summary line."
    assert first.key_moments[0].text == "（一括）Moment one."
    assert first.prose_shows_english_original is False
    cached = json.loads(match_cache_path(tmp_path).read_text(encoding="utf-8"))
    assert cached["rules"] == rules_identity()
    assert cached["batch_format"] == "batch-2"
    assert len(cached["entries"]) == 5

    # Second load hits per-string cache with zero calls.
    second = localize_public_match_report(
        english, "ja", tmp_path, single, batch_translator=batch
    )
    assert second.match_summary == first.match_summary
    assert len(batch.calls) == 1


def test_batch_deduplicates_identical_english_strings(tmp_path: Path) -> None:
    english = _report(
        match_summary="Hold mid.",
        key_moments=[PublicMatchReportItem(text="Hold mid.", role="observation")],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=["Hold mid."],
        limitations=[],
    )
    batch = _BatchTranslator()
    localized = localize_public_match_report(
        english, "ja", tmp_path, None, batch_translator=batch
    )
    assert batch.calls == [[("match_summary", "Hold mid.", "summary")]]
    assert localized.match_summary == "（一括）Hold mid."
    assert localized.key_moments[0].text == "（一括）Hold mid."
    assert localized.next_match_advice == ["（一括）Hold mid."]
    cached = json.loads(match_cache_path(tmp_path).read_text(encoding="utf-8"))
    assert len(cached["entries"]) == 1


def test_batch_whole_failure_keeps_english_and_does_not_fall_back_per_item(
    tmp_path: Path,
) -> None:
    # Seed one entry via single-item path first.
    partial = _report(
        match_summary="Cached line.",
        key_moments=[],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    localize_public_match_report(partial, "ja", tmp_path, _Translator())

    english = _report(
        match_summary="Cached line.",
        key_moments=[PublicMatchReportItem(text="Uncached line.", role="observation")],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    single = _Translator()
    batch = _BatchTranslator(fail_whole=True)
    result = localize_public_match_report(
        english, "ja", tmp_path, single, batch_translator=batch
    )
    assert single.calls == []
    assert len(batch.calls) == 1
    assert result.match_summary == "（訳）Cached line."
    assert result.key_moments[0].text == "Uncached line."
    assert result.prose_shows_english_original is True
    assert last_match_translation_diagnostics().provider_failures == ["Uncached line."]


def test_batch_partial_failure_caches_valid_and_retries_only_missing(
    tmp_path: Path,
) -> None:
    english = _report(
        match_summary="Line one.",
        key_moments=[
            PublicMatchReportItem(text="Line two.", role="observation"),
            PublicMatchReportItem(text="Line three.", role="interpretation"),
        ],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    first_batch = _BatchTranslator(
        drop_ids={"key_moment_0"}, invalid_ids={"key_moment_1"}
    )
    first = localize_public_match_report(
        english, "ja", tmp_path, None, batch_translator=first_batch
    )
    assert first.match_summary == "（一括）Line one."
    assert first.key_moments[0].text == "Line two."
    assert first.key_moments[1].text == "Line three."
    assert first.prose_shows_english_original is True
    assert last_match_translation_diagnostics().provider_failures == [
        "Line two.",
        "Line three.",
    ]

    second_batch = _BatchTranslator()
    second = localize_public_match_report(
        english, "ja", tmp_path, None, batch_translator=second_batch
    )
    assert second_batch.calls == [
        [
            ("key_moment_0", "Line two.", "observation"),
            ("key_moment_1", "Line three.", "interpretation"),
        ]
    ]
    assert second.key_moments[0].text == "（一括）Line two."
    assert second.key_moments[1].text == "（一括）Line three."
    assert second.prose_shows_english_original is False


def test_batch_faithfulness_hit_is_logged_and_keeps_japanese(tmp_path: Path) -> None:
    english = _report(
        match_summary="You had low ink at death.",
        key_moments=[],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    batch = _BatchTranslator(causal_ids={"match_summary"})
    result = localize_public_match_report(
        english, "ja", tmp_path, None, batch_translator=batch
    )
    assert result.match_summary.startswith("マップを見なかったことがデスの原因です。")
    assert result.prose_shows_english_original is False
    assert last_match_translation_diagnostics().faithfulness_rejections == [
        "You had low ink at death."
    ]


def test_batch_translator_is_only_used_for_japanese(tmp_path: Path) -> None:
    english = _report(
        match_summary="Hold mid.",
        key_moments=[],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )
    single = _Translator()
    batch = _BatchTranslator()
    french = localize_public_match_report(
        english, "fr", tmp_path, single, batch_translator=batch
    )
    assert french.match_summary == "[fr] Hold mid."
    assert single.calls == ["Hold mid."]
    assert batch.calls == []


def test_match_translation_batch_setting_defaults_off(
    monkeypatch, tmp_path: Path
) -> None:
    from public_site.settings import PublicSettings

    monkeypatch.setenv("PUBLIC_LOAD_DOTENV", "0")
    monkeypatch.setenv("PUBLIC_ROOT", str(tmp_path / "root"))
    monkeypatch.setenv("PUBLIC_DEV_MODE", "1")
    monkeypatch.delenv("PUBLIC_MATCH_TRANSLATION_BATCH", raising=False)
    assert PublicSettings.from_env().match_translation_batch is False
    monkeypatch.setenv("PUBLIC_MATCH_TRANSLATION_BATCH", "1")
    assert PublicSettings.from_env().match_translation_batch is True


def test_concurrent_first_ja_views_without_analysis_dir_run_one_batch(
    tmp_path: Path,
) -> None:
    from types import SimpleNamespace

    from public_site.match_report_persist import MATCH_PROJECTION
    from public_site.models import Submission
    from public_site.notices import NoticeSender
    from public_site.service import SubmissionService
    from public_site.settings import PublicSettings
    from public_site.storage import LocalStorage
    from public_site.store import PublicStore

    class _ThreadSafeReportStore:
        def __init__(self, result_json: dict) -> None:
            self._lock = threading.Lock()
            self.result_json = result_json
            self.localized_cache: dict = {}

        def get(self, submission_id: str):
            with self._lock:
                return SimpleNamespace(
                    submission_id=submission_id,
                    publication_state="verified",
                    result_json=self.result_json,
                    localized_cache=dict(self.localized_cache),
                )

        def merge_localized_cache(self, submission_id: str, entries: dict, now) -> None:
            del submission_id, now
            with self._lock:
                for locale, fragment in entries.items():
                    self.localized_cache[locale] = fragment

        def list_active_media_assets(self, submission_id: str) -> list:
            del submission_id
            return []

    envelope = {
        "projection": MATCH_PROJECTION,
        "report": {
            "report_schema_version": "m4d-1",
            "match_summary": "Hold mid.",
            "key_moments": [
                {
                    "text": "You died at 2:00.",
                    "role": "observation",
                    "evidence_aliases": ["E1"],
                }
            ],
            "strengths": [],
            "improvement_opportunity": None,
            "next_match_advice": ["Check the map."],
            "supporting_evidence": ["E1"],
            "knowledge_ids": [],
            "knowledge_grounding": "none",
            "limitations": [],
            "lens": "holistic",
        },
    }
    root = tmp_path / "public"
    root.mkdir()
    store = PublicStore(root)
    settings = PublicSettings(
        root=root,
        config_path=tmp_path / "config.yaml",
        static_dir=tmp_path / "static",
        dev_mode=True,
        worker_id="worker-test",
        public_base_url="http://coach.example",
    )
    started = threading.Event()
    release = threading.Event()
    batch = _BatchTranslator(started=started, delay=release)
    service = SubmissionService(
        settings,
        store,
        LocalStorage(root / "objects"),
        NoticeSender(settings),
        batch_translator=batch,
    )
    service.report_store = _ThreadSafeReportStore(envelope)  # type: ignore[assignment]
    submission = Submission(
        id="c" * 32,
        access_token_hash="d" * 64,
        status="complete",
        step="ready",
        outcome="coached",
        coaching_pipeline="match_v2",
        analysis_dir=None,
        created_at="2026-12-17T16:00:00Z",
        updated_at="2026-12-17T16:00:00Z",
        expires_at="2027-01-16T16:00:00Z",
    )
    results: list[PublicMatchReport | None] = []
    errors: list[BaseException] = []

    def _worker() -> None:
        try:
            results.append(service._project_match_report(submission, "ja"))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=_worker)
    t2 = threading.Thread(target=_worker)
    t1.start()
    assert started.wait(timeout=5)
    t2.start()
    # Give t2 a moment to block on the per-(submission, locale) lock.
    threading.Event().wait(timeout=0.05)
    release.set()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert errors == []
    assert len(batch.calls) == 1
    assert len(results) == 2
    for res in results:
        assert res is not None
        assert res.match_summary == "（一括）Hold mid."
        assert res.key_moments[0].text == "（一括）You died at 2:00."
        assert res.prose_shows_english_original is False
    ja_cache = service.report_store.localized_cache["ja"]
    assert ja_cache["rules"] == rules_identity()
    assert len(ja_cache["entries"]) == 3


def test_reversed_roster_count_is_rejected_back_to_english(tmp_path: Path) -> None:
    from splatoon3_ai_coach.coach.translation import BatchTranslationResult

    english = _report(
        match_summary="The roster reached 0v2 before recovering.",
        key_moments=[
            PublicMatchReportItem(
                text="Moved from 3v4 to 4v3 and stayed 0v2.", role="observation"
            ),
            PublicMatchReportItem(text="Full-width 0v2 check.", role="observation"),
        ],
        strengths=[],
        improvement_opportunity=None,
        next_match_advice=[],
        limitations=[],
    )

    def _batch(items, locale: str):
        del items, locale
        return BatchTranslationResult(
            translations={
                "match_summary": "人数状況は2対0になりました。",
                "key_moment_0": "3対4から4対3になり、0対2でした。",
                "key_moment_1": "全角の２対０です。",
            }
        )

    result = localize_public_match_report(
        english, "ja", tmp_path, None, batch_translator=_batch
    )
    assert result.match_summary == "The roster reached 0v2 before recovering."
    assert result.key_moments[0].text == "3対4から4対3になり、0対2でした。"
    assert result.key_moments[1].text == "Full-width 0v2 check."
    assert result.prose_shows_english_original is True
    assert last_match_translation_diagnostics().provider_failures == [
        "The roster reached 0v2 before recovering.",
        "Full-width 0v2 check.",
    ]

    # Sequential path rejects reversed counts as well.
    seq = localize_public_match_report(
        _report(
            match_summary="Reached 0v2.",
            key_moments=[],
            strengths=[],
            improvement_opportunity=None,
            next_match_advice=[],
            limitations=[],
        ),
        "ja",
        tmp_path / "seq",
        lambda _text, _loc: "2対0になりました。",
    )
    assert seq.match_summary == "Reached 0v2."
    assert seq.prose_shows_english_original is True
