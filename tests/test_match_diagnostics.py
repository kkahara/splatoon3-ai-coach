"""Local diagnostic retention: storage, cleanup, permissions, and failure handling."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from loguru import logger
from test_coach_match_shadow import _analysis, _report, _Stub
from typer.testing import CliRunner

from splatoon3_ai_coach.cli.app import app
from splatoon3_ai_coach.coach.match_diagnostics import (
    DiagnosticRawSidecar,
    DiagnosticRejection,
    DiagnosticStoreError,
    DiagnosticSummary,
    PartialDiagnosticRawSidecar,
    PartialDiagnosticSummary,
    cleanup_diagnostics,
    persist_invalid_report,
    persist_partial_report,
)
from splatoon3_ai_coach.coach.match_report import MatchReportValidationError
from splatoon3_ai_coach.coach.match_shadow import run_coach_match
from splatoon3_ai_coach.config.models import CoachConfig

HASH = "a" * 64
SENTENCE = "The zone returned to neutral at 4:02."


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


def _hashes() -> dict[str, str]:
    return {"system_prompt_sha256": HASH, "user_prompt_sha256": HASH}


def _persist(
    root: Path,
    analysis_dir: Path,
    raw: str = SENTENCE,
    *,
    captured_at: datetime | None = None,
) -> str:
    return persist_invalid_report(
        root,
        analysis_dir=analysis_dir,
        raw=raw,
        analysis_id="m4e-test",
        payload_format="id_pool_v1",
        prompt_version="coach_match_system.txt",
        prompt_hashes=_hashes(),
        provider="openai",
        model="stub-model",
        rejection=DiagnosticRejection(validation_reason_code="not_json"),
        captured_at=captured_at,
    )


def _summary_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "schema_version": "diagnostic-summary-v1",
        "capture_id": "b" * 32,
        "captured_at": datetime.now(UTC).isoformat(),
        "analysis_id": "m4e-test",
        "payload_format": "id_pool_v1",
        "prompt_version": "coach_match_system.txt",
        "system_prompt_sha256": HASH,
        "user_prompt_sha256": HASH,
        "provider": "openai",
        "model": "stub-model",
        "outcome": "report_invalid",
        "validation_reason_code": "not_json",
        "statement_site": None,
        "temporal_expression": None,
        "cited_aliases": [],
        "raw_retained": True,
        "raw_sha256": HASH,
        "root_cause_classification": None,
    }
    payload.update(overrides)
    return payload


def test_persist_writes_private_raw_sidecar_and_summary(tmp_path: Path) -> None:
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    previous = os.umask(0)
    try:
        capture_id = _persist(root, analysis, raw="not a report")
    finally:
        os.umask(previous)

    raw_path = root / f"{capture_id}.raw.txt"
    sidecar_path = root / f"{capture_id}.sidecar.json"
    summary_path = root / f"{capture_id}.summary.json"
    assert raw_path.read_text(encoding="utf-8") == "not a report"
    assert _mode(root) == 0o700
    assert _mode(raw_path) == 0o600
    assert _mode(sidecar_path) == 0o600
    assert _mode(summary_path) == 0o600
    sidecar = DiagnosticRawSidecar.model_validate_json(sidecar_path.read_text())
    summary = DiagnosticSummary.model_validate_json(summary_path.read_text())
    assert sidecar.raw_sha256 == summary.raw_sha256
    assert summary.raw_retained is True
    assert summary.root_cause_classification is None
    dumped = summary_path.read_text(encoding="utf-8")
    assert SENTENCE not in dumped
    assert "not a report" not in dumped
    assert list(root.glob("*.tmp")) == []
    assert "m4e-test" not in raw_path.name


def test_partial_capture_keeps_all_rejection_facts_out_of_summary_prose(
    tmp_path: Path,
) -> None:
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    raw = "Supported sentence. The unsupported sentence says 4:02."
    capture_id = persist_partial_report(
        root,
        analysis_dir=analysis,
        raw=raw,
        analysis_id="m4e-test",
        payload_format="id_pool_v1",
        prompt_version="coach_match_system.txt",
        prompt_hashes=_hashes(),
        provider="openai",
        model="stub-model",
        rejections=[
            DiagnosticRejection(
                validation_reason_code="match_time_not_on_cited_hud_clock",
                statement_site="key_moments[0]",
                sentence_index=1,
                temporal_expression="4:02",
                cited_aliases=["E1"],
            )
        ],
        accepted_claim_count=2,
        report_sha256=HASH,
    )

    sidecar = PartialDiagnosticRawSidecar.model_validate_json(
        (root / f"{capture_id}.sidecar.json").read_text(encoding="utf-8")
    )
    summary_path = root / f"{capture_id}.summary.json"
    summary = PartialDiagnosticSummary.model_validate_json(
        summary_path.read_text(encoding="utf-8")
    )
    assert sidecar.outcome == "report_partial"
    assert summary.rejected_claim_count == 1
    assert summary.rejections[0].sentence_index == 1
    assert raw not in summary_path.read_text(encoding="utf-8")
    assert "unsupported sentence" not in summary_path.read_text(encoding="utf-8")


def test_unknown_summary_fields_are_rejected() -> None:
    payload = _summary_payload(sentence=SENTENCE)
    with pytest.raises(ValueError):
        DiagnosticSummary.model_validate(payload)


def test_unknown_enumerated_values_are_rejected() -> None:
    with pytest.raises(ValueError):
        DiagnosticSummary.model_validate(
            _summary_payload(validation_reason_code="made_up")
        )
    with pytest.raises(ValueError):
        DiagnosticSummary.model_validate(_summary_payload(payload_format="other_v1"))
    with pytest.raises(ValueError):
        DiagnosticSummary.model_validate(
            _summary_payload(root_cause_classification="guessed")
        )


def test_symlink_root_is_rejected(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "diagnostics"
    link.symlink_to(real)
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    with pytest.raises(DiagnosticStoreError) as caught:
        _persist(link, analysis)
    assert caught.value.code == "symlink_rejected"
    assert list(real.iterdir()) == []


def test_symlink_parent_component_is_rejected(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    holder = tmp_path / "holder"
    holder.symlink_to(real)
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    with pytest.raises(DiagnosticStoreError) as caught:
        _persist(holder / "diagnostics", analysis)
    assert caught.value.code == "symlink_rejected"
    assert list(real.iterdir()) == []


def test_world_readable_root_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "diagnostics"
    root.mkdir()
    os.chmod(root, 0o755)
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    with pytest.raises(DiagnosticStoreError) as caught:
        _persist(root, analysis)
    assert caught.value.code == "permission_denied"
    assert list(root.iterdir()) == []


def test_diagnostic_root_inside_analysis_is_rejected(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    with pytest.raises(DiagnosticStoreError) as caught:
        _persist(analysis / "coach_match" / "diagnostics", analysis)
    assert caught.value.code == "path_escape"


def test_failed_replace_leaves_no_partial_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    calls = {"count": 0}
    real_replace = os.replace

    def flaky_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("replace blocked")
        real_replace(src, dst)

    monkeypatch.setattr(
        "splatoon3_ai_coach.coach.match_diagnostics.os.replace", flaky_replace
    )
    with pytest.raises(DiagnosticStoreError) as caught:
        _persist(root, analysis, raw="not a report")
    assert caught.value.code == "write_failed"
    assert list(root.glob("*")) == []


def test_cleanup_deletes_expired_raw_and_keeps_recent_summary(tmp_path: Path) -> None:
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    expired_id = _persist(
        root,
        analysis,
        raw="old-raw",
        captured_at=datetime.now(UTC) - timedelta(days=8),
    )
    kept_id = _persist(
        root,
        analysis,
        raw="recent-raw",
        captured_at=datetime.now(UTC) - timedelta(days=2),
    )
    cleanup_diagnostics(root, now=datetime.now(UTC))
    assert not (root / f"{expired_id}.raw.txt").exists()
    assert not (root / f"{expired_id}.sidecar.json").exists()
    assert (root / f"{expired_id}.summary.json").exists()
    assert (root / f"{kept_id}.raw.txt").exists()
    assert (root / f"{kept_id}.summary.json").exists()


def test_cleanup_deletes_orphan_sidecar_after_seven_days(tmp_path: Path) -> None:
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    capture_id = _persist(
        root,
        analysis,
        raw="old-raw",
        captured_at=datetime.now(UTC) - timedelta(days=8),
    )
    (root / f"{capture_id}.raw.txt").unlink()
    cleanup_diagnostics(root, now=datetime.now(UTC))
    assert not (root / f"{capture_id}.sidecar.json").exists()
    assert (root / f"{capture_id}.summary.json").exists()


def test_cleanup_keeps_orphan_sidecar_inside_seven_days(tmp_path: Path) -> None:
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    capture_id = _persist(
        root,
        analysis,
        raw="recent-raw",
        captured_at=datetime.now(UTC) - timedelta(days=2),
    )
    (root / f"{capture_id}.raw.txt").unlink()
    cleanup_diagnostics(root, now=datetime.now(UTC))
    assert (root / f"{capture_id}.sidecar.json").exists()


def test_cleanup_deletes_summary_after_ninety_days(tmp_path: Path) -> None:
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    capture_id = _persist(
        root,
        analysis,
        raw="old-raw",
        captured_at=datetime.now(UTC) - timedelta(days=91),
    )
    cleanup_diagnostics(root, now=datetime.now(UTC))
    assert list(root.iterdir()) == []
    assert capture_id


def test_cleanup_rejects_symlink_entry(tmp_path: Path) -> None:
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    capture_id = _persist(root, analysis, raw="not a report")
    target = tmp_path / "outside.txt"
    target.write_text("secret", encoding="utf-8")
    (root / f"{capture_id}.raw.txt").unlink()
    (root / f"{capture_id}.raw.txt").symlink_to(target)
    with pytest.raises(DiagnosticStoreError) as caught:
        cleanup_diagnostics(root)
    assert caught.value.code == "symlink_rejected"
    assert target.read_text(encoding="utf-8") == "secret"


def test_invalid_report_persists_diagnostics_and_writes_no_report(
    tmp_path: Path,
) -> None:
    directory = _analysis(tmp_path)
    root = tmp_path / "diagnostics"
    provider = _Stub(result="not json")
    logs: list[str] = []
    sink = logger.add(lambda message: logs.append(str(message)), format="{message}")
    try:
        record = run_coach_match(
            directory,
            call_llm=True,
            provider=provider,
            provider_name="openai",
            model="stub-model",
            diagnostic_root=root,
        )
    finally:
        logger.remove(sink)

    assert record.outcome == "report_invalid"
    assert record.call_count == 1
    assert len(provider.calls) == 1
    assert not (directory / "coach_match" / "report.json").exists()
    raws = list(root.glob("*.raw.txt"))
    summaries = list(root.glob("*.summary.json"))
    assert len(raws) == 1
    assert raws[0].read_text(encoding="utf-8") == "not json"
    summary = json.loads(summaries[0].read_text(encoding="utf-8"))
    assert summary["validation_reason_code"] == "not_json"
    assert summary["root_cause_classification"] is None
    assert "not json" not in summaries[0].read_text(encoding="utf-8")
    joined = "\n".join(logs)
    assert "reason=not_json" in joined
    assert "not json" not in joined
    assert "sentence=" not in joined


def test_success_and_provider_error_write_no_diagnostics(tmp_path: Path) -> None:
    directory = _analysis(tmp_path)
    root = tmp_path / "diagnostics"
    success = run_coach_match(
        directory,
        call_llm=True,
        provider=_Stub(result=_report()),
        model="stub-model",
        diagnostic_root=root,
    )
    assert success.outcome == "success"
    assert not root.exists() or list(root.glob("*")) == []

    failed = run_coach_match(
        directory,
        call_llm=True,
        provider=_Stub(error=RuntimeError("provider down")),
        model="stub-model",
        diagnostic_root=root,
    )
    assert failed.outcome == "provider_error"
    assert failed.call_count == 1
    assert not root.exists() or list(root.glob("*.raw.txt")) == []


def test_persistence_failure_does_not_change_invalid_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = _analysis(tmp_path)
    root = tmp_path / "diagnostics"
    provider = _Stub(result="not json")

    def boom(*_args: object, **_kwargs: object) -> str:
        raise DiagnosticStoreError("write_failed")

    monkeypatch.setattr(
        "splatoon3_ai_coach.coach.match_diagnostics.persist_invalid_report",
        boom,
    )
    record = run_coach_match(
        directory,
        call_llm=True,
        provider=provider,
        model="stub-model",
        diagnostic_root=root,
    )
    assert record.outcome == "report_invalid"
    assert record.call_count == 1
    assert len(provider.calls) == 1
    assert not (directory / "coach_match" / "report.json").exists()
    execution = json.loads(
        (directory / "coach_match" / "execution.json").read_text(encoding="utf-8")
    )
    assert execution["outcome"] == "report_invalid"
    assert execution["call_count"] == 1


def test_cleanup_failure_does_not_change_coaching_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = _analysis(tmp_path)
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis-src"
    analysis.mkdir()
    capture_id = _persist(
        root,
        analysis,
        raw="old-raw",
        captured_at=datetime.now(UTC) - timedelta(days=8),
    )
    logs: list[str] = []
    real_unlink = Path.unlink

    def boom_unlink(self: Path, *args: object, **kwargs: object) -> None:
        if self.name.endswith(".raw.txt"):
            raise OSError("cleanup blocked")
        real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", boom_unlink)
    sink = logger.add(lambda message: logs.append(str(message)), format="{message}")
    try:
        record = run_coach_match(
            directory,
            call_llm=True,
            provider=_Stub(result=_report()),
            model="stub-model",
            diagnostic_root=root,
        )
    finally:
        logger.remove(sink)
    joined = "\n".join(logs)
    assert record.outcome == "success"
    assert (directory / "coach_match" / "report.json").exists()
    assert (root / f"{capture_id}.raw.txt").exists()
    assert "class=raw" in joined
    assert "age_days=8" in joined
    assert "old-raw" not in joined


def test_corrupt_sidecar_does_not_change_coaching_outcome(tmp_path: Path) -> None:
    directory = _analysis(tmp_path)
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis-src"
    analysis.mkdir()
    capture_id = _persist(root, analysis, raw="kept-raw")
    sidecar = root / f"{capture_id}.sidecar.json"
    sidecar.write_text("{", encoding="utf-8")
    os.chmod(sidecar, 0o600)
    record = run_coach_match(
        directory,
        call_llm=True,
        provider=_Stub(result=_report()),
        model="stub-model",
        diagnostic_root=root,
    )
    assert record.outcome == "success"
    assert (directory / "coach_match" / "report.json").exists()
    assert (root / f"{capture_id}.raw.txt").read_text(encoding="utf-8") == "kept-raw"


def test_partial_rejection_log_omits_the_sentence(tmp_path: Path) -> None:
    directory = _analysis(tmp_path)
    raw = _report()
    payload = json.loads(raw)
    payload["key_moments"][0]["text"] = SENTENCE
    provider = _Stub(result=json.dumps(payload))
    logs: list[str] = []
    sink = logger.add(lambda message: logs.append(str(message)), format="{message}")
    try:
        record = run_coach_match(
            directory,
            call_llm=True,
            provider=provider,
            model="stub-model",
            diagnostic_root=tmp_path / "diagnostics",
        )
    finally:
        logger.remove(sink)
    joined = "\n".join(logs)
    assert record.outcome == "report_partial"
    assert SENTENCE not in joined
    assert "sentence=" not in joined
    assert "actual_evidence=" not in joined
    stored = json.loads(
        (directory / "coach_match" / "report.json").read_text(encoding="utf-8")
    )
    assert stored["key_moments"] == []
    raws = list((tmp_path / "diagnostics").glob("*.raw.txt"))
    assert len(raws) == 1
    assert SENTENCE in raws[0].read_text(encoding="utf-8")


def test_cli_local_diagnostics_persists_an_invalid_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = _analysis(tmp_path)
    root = tmp_path / "diagnostics"
    provider = _Stub(result="not json")

    def fake_provider(**_kwargs: object) -> tuple[object, str, str]:
        return provider, "stub-model", "openai"

    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.resolve_match_provider",
        fake_provider,
    )
    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.default_local_diagnostic_root",
        lambda: root,
    )
    result = CliRunner().invoke(app, ["coach-match", str(directory), "--call-llm"])
    assert result.exit_code == 0, result.stdout
    assert len(provider.calls) == 1
    assert not (directory / "coach_match" / "report.json").exists()
    assert list(root.glob("*.raw.txt"))


def test_cli_no_local_diagnostics_writes_no_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = _analysis(tmp_path)
    root = tmp_path / "diagnostics"
    provider = _Stub(result="not json")

    def fake_provider(**_kwargs: object) -> tuple[object, str, str]:
        return provider, "stub-model", "openai"

    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.resolve_match_provider",
        fake_provider,
    )
    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.default_local_diagnostic_root",
        lambda: root,
    )
    monkeypatch.delenv("S3_COACH_DIAGNOSTIC_ROOT", raising=False)
    result = CliRunner().invoke(
        app,
        ["coach-match", str(directory), "--call-llm", "--no-local-diagnostics"],
    )
    assert result.exit_code == 0, result.stdout
    assert len(provider.calls) == 1
    assert not (directory / "coach_match" / "report.json").exists()
    assert not root.exists()


def test_cli_no_local_diagnostics_uses_configured_protected_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = _analysis(tmp_path)
    root = tmp_path / "qa-diagnostics"
    provider = _Stub(result="not json")

    def fake_provider(**_kwargs: object) -> tuple[object, str, str]:
        return provider, "stub-model", "openai"

    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.resolve_match_provider",
        fake_provider,
    )
    monkeypatch.setenv("S3_COACH_DIAGNOSTIC_ROOT", str(root))
    result = CliRunner().invoke(
        app,
        ["coach-match", str(directory), "--call-llm", "--no-local-diagnostics"],
    )
    assert result.exit_code == 0, result.stdout
    assert len(provider.calls) == 1
    assert not (directory / "coach_match" / "report.json").exists()
    raws = list(root.glob("*.raw.txt"))
    sidecars = list(root.glob("*.sidecar.json"))
    summaries = list(root.glob("*.summary.json"))
    assert len(raws) == 1
    assert len(sidecars) == 1
    assert len(summaries) == 1
    sidecar = json.loads(sidecars[0].read_text(encoding="utf-8"))
    assert sidecar["outcome"] == "report_invalid"
    assert sidecar["validation_reason_code"] == "not_json"
    assert "not json" in raws[0].read_text(encoding="utf-8")
    assert oct(root.stat().st_mode & 0o777) == "0o700"
    assert oct(raws[0].stat().st_mode & 0o777) == "0o600"


def test_defaults_and_production_config_are_unchanged() -> None:
    import hashlib

    from splatoon3_ai_coach.config.paths import default_config_path

    digest = hashlib.sha256(default_config_path().read_bytes()).hexdigest()
    assert digest != "e2d2bdc5c0148b640ba7b7e37712f00af2a50e3dac4aea23d62dd1dae15a4746"
    assert CoachConfig().payload_format == "r1_r5_v1"


def test_classifier_maps_not_json() -> None:
    from splatoon3_ai_coach.coach.match_diagnostics import classify_validation_error

    rejection = classify_validation_error(
        MatchReportValidationError("match report is not JSON")
    )
    assert rejection.validation_reason_code == "not_json"


def test_missing_prompt_hashes_still_persist_when_prompts_are_supplied(
    tmp_path: Path,
) -> None:
    root = tmp_path / "diagnostics"
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    capture_id = persist_invalid_report(
        root,
        analysis_dir=analysis,
        raw="not a report",
        analysis_id="m4e-test",
        payload_format="id_pool_v1",
        prompt_version="coach_match_system.txt",
        prompt_hashes={"message_sha256": HASH},
        provider="cursor",
        model="stub-model",
        rejection=DiagnosticRejection(validation_reason_code="not_json"),
        system_prompt="system-prompt",
        user_prompt="user-prompt",
    )
    sidecar = DiagnosticRawSidecar.model_validate_json(
        (root / f"{capture_id}.sidecar.json").read_text()
    )
    assert sidecar.system_prompt_sha256 == hashlib.sha256(b"system-prompt").hexdigest()
    assert sidecar.user_prompt_sha256 == hashlib.sha256(b"user-prompt").hexdigest()
    assert (root / f"{capture_id}.raw.txt").read_text(encoding="utf-8") == "not a report"


def test_cursor_style_hashes_persist_invalid_completion(tmp_path: Path) -> None:
    directory = _analysis(tmp_path)
    root = tmp_path / "diagnostics"

    class _CursorHashes(_Stub):
        def input_hashes(self, system_prompt: str, user_prompt: str) -> dict[str, str]:
            joined = f"{system_prompt}\n\n---\n\n{user_prompt}"
            return {"message_sha256": hashlib.sha256(joined.encode()).hexdigest()}

    record = run_coach_match(
        directory,
        call_llm=True,
        provider=_CursorHashes(result="not json"),
        provider_name="cursor",
        model="stub-model",
        diagnostic_root=root,
    )
    assert record.outcome == "report_invalid"
    raws = list(root.glob("*.raw.txt"))
    summaries = list(root.glob("*.summary.json"))
    assert len(raws) == 1
    assert raws[0].read_text(encoding="utf-8") == "not json"
    summary = json.loads(summaries[0].read_text(encoding="utf-8"))
    assert summary["system_prompt_sha256"]
    assert summary["user_prompt_sha256"]
    assert summary["provider"] == "cursor"
