"""Tests for the R1+R5 eight-call pilot harness."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from splatoon3_ai_coach.coach.llm_client import LLMProvider

HARNESS = (
    Path(__file__).resolve().parents[1]
    / "evaluations/payload_usefulness_20261221/r1_r5_controlled_evaluation/harness"
)


def _load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, HARNESS / filename)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


frozen_contract = _load_module("r1r5_frozen_contract", "frozen_contract.py")
sys.modules["frozen_contract"] = frozen_contract
pilot_runner = _load_module("r1r5_pilot_runner", "pilot_runner.py")


class _Stub(LLMProvider):
    """In-process provider for harness tests."""

    def __init__(self, result: str) -> None:
        self.result = result
        self.model = "stub-model"

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        return self.result


def test_verify_frozen_inputs_passes() -> None:
    """Frozen closeout contexts and R1+R5 files still match the closed pilot.

    Current production config and serving prompt are allowed to change after
    the authorized r1_r5_v1 activation. This test does not require those live
    files to keep the closed-pilot hashes.
    """
    for frozen in frozen_contract.FROZEN_MATCHES.values():
        ctx_bytes = frozen.context_path.read_bytes()
        assert hashlib_hex(ctx_bytes) == frozen.context_sha256
        candidate_bytes = frozen.candidate_path.read_bytes()
        assert hashlib_hex(candidate_bytes) == frozen.candidate_user_prompt_sha256


def hashlib_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_prepare_writes_user_prompt_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prepare stores user_prompt.json with the expected SHA-256."""
    monkeypatch.setattr(pilot_runner, "PILOT_ROOT", tmp_path / "pilot")
    record = pilot_runner.prepare_arm("match_D", "control_id_pool_v1")
    prompt_path = tmp_path / "pilot/match_D/control_id_pool_v1/user_prompt.json"
    assert prompt_path.is_file()
    assert record.user_prompt_sha256 == frozen_contract.FROZEN_MATCHES[
        "match_D"
    ].control_user_prompt_sha256
    assert (
        pilot_runner.sha256_bytes(prompt_path.read_bytes())
        == record.user_prompt_sha256
    )


def test_run_one_call_invalid_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Invalid completions are kept; report.json is not written."""
    monkeypatch.setattr(pilot_runner, "PILOT_ROOT", tmp_path / "pilot")
    stub = _Stub(result='{"not": "a valid report"}')
    record = pilot_runner.run_one_call(
        "match_D",
        "control_id_pool_v1",
        stub,
        provider_name="stub",
        model_label="stub-model",
    )
    arm = tmp_path / "pilot/match_D/control_id_pool_v1"
    assert record.outcome == "report_invalid"
    assert (arm / "raw_completion.json").is_file()
    assert not (arm / "report.json").is_file()
    validation = json.loads((arm / "validation.json").read_text(encoding="utf-8"))
    assert validation["outcome"] == "report_invalid"


def test_run_one_call_refuses_second_without_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One call per arm unless allow_overwrite is set."""
    monkeypatch.setattr(pilot_runner, "PILOT_ROOT", tmp_path / "pilot")
    closeout_report = (
        Path(__file__).resolve().parents[1]
        / "evaluations/current_path_qa_complete_20261221/match_D/coach_match/report.json"
    )
    stub = _Stub(result=closeout_report.read_text(encoding="utf-8"))
    first = pilot_runner.run_one_call(
        "match_D",
        "control_id_pool_v1",
        stub,
        provider_name="stub",
        model_label="stub-model",
    )
    assert first.outcome == "success"
    second = pilot_runner.run_one_call(
        "match_D",
        "control_id_pool_v1",
        stub,
        provider_name="stub",
        model_label="stub-model",
    )
    assert second.call_count == 1
    assert second.outcome == "success"