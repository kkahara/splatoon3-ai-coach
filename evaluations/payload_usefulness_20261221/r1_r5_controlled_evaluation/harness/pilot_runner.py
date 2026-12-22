"""Run one pilot arm: frozen user prompt, one LLM call, registry validation.

Writes only under ``r1_r5_controlled_evaluation/pilot/``.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from frozen_contract import (
    CONDITIONS,
    CONFIG_PATH,
    EXPECTED_CONFIG_SHA256,
    EXPECTED_SYSTEM_PROMPT_SHA256,
    FROZEN_MATCHES,
    PILOT_ROOT,
    ROOT,
    Condition,
    FrozenMatch,
    MatchId,
)
from pydantic import BaseModel, ConfigDict, Field

from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.coach.match_coaching import generate_match_coaching
from splatoon3_ai_coach.coach.match_context import PROMPT_VERSION, MatchCoachingContext
from splatoon3_ai_coach.coach.match_payload import serialize_coach_payload
from splatoon3_ai_coach.coach.match_report import (
    MatchReportValidationError,
    validate_match_coaching_report,
)
from splatoon3_ai_coach.coach.prompts import load_match_system_prompt

USER_PROMPT_FILENAME = "user_prompt.json"
EXECUTION_FILENAME = "execution.json"
RAW_COMPLETION_FILENAME = "raw_completion.json"
REPORT_FILENAME = "report.json"
VALIDATION_FILENAME = "validation.json"

PilotOutcome = Literal[
    "prepared",
    "success",
    "report_invalid",
    "provider_error",
    "frozen_input_mismatch",
    "already_executed",
]


class PilotExecutionRecord(BaseModel):
    """One pilot call. No prompt body and no exception text."""

    model_config = ConfigDict(extra="forbid")

    pilot_schema_version: str = "r1r5-pilot-1"
    match_id: MatchId
    condition: Condition
    call_count: int
    outcome: PilotOutcome
    provider: str | None = None
    model: str | None = None
    context_path: str
    context_sha256: str
    user_prompt_sha256: str
    user_prompt_bytes: int
    prompt_version: str
    prompt_hashes: dict[str, str] | None = None
    config_sha256: str
    system_prompt_sha256: str
    response_model: str | None = None
    token_usage: dict[str, int] | None = None
    validation_errors: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class VerifyResult:
    """Outcome of a frozen-input verification pass."""

    ok: bool
    messages: list[str]


def sha256_bytes(data: bytes) -> str:
    """Return SHA-256 hex digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    """Return SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_dir(match_id: MatchId, condition: Condition) -> Path:
    """Directory for one match and condition under ``pilot/``."""
    return PILOT_ROOT / match_id / condition


def verify_frozen_inputs(*, config_path: Path | None = None) -> VerifyResult:
    """Check config, system prompt, contexts, and user prompts against protocol."""
    messages: list[str] = []
    ok = True
    config_file = config_path or CONFIG_PATH
    config_bytes = config_file.read_bytes()
    config_hash = sha256_bytes(config_bytes)
    if config_hash != EXPECTED_CONFIG_SHA256:
        ok = False
        messages.append(
            f"config hash mismatch: {config_hash} != {EXPECTED_CONFIG_SHA256}"
        )
    system_prompt = load_match_system_prompt()
    system_hash = sha256_text(system_prompt)
    if system_hash != EXPECTED_SYSTEM_PROMPT_SHA256:
        ok = False
        messages.append(
            f"system prompt hash mismatch: {system_hash} != "
            f"{EXPECTED_SYSTEM_PROMPT_SHA256}"
        )
    for frozen in FROZEN_MATCHES.values():
        ctx_bytes = frozen.context_path.read_bytes()
        if sha256_bytes(ctx_bytes) != frozen.context_sha256:
            ok = False
            messages.append(f"{frozen.match_id} context hash mismatch")
        context = MatchCoachingContext.model_validate_json(ctx_bytes)
        control = serialize_coach_payload(context, "id_pool_v1")
        if sha256_text(control) != frozen.control_user_prompt_sha256:
            ok = False
            messages.append(f"{frozen.match_id} id_pool_v1 prompt hash mismatch")
        candidate_bytes = frozen.candidate_path.read_bytes()
        if sha256_bytes(candidate_bytes) != frozen.candidate_user_prompt_sha256:
            ok = False
            messages.append(f"{frozen.match_id} r1_r5 file hash mismatch")
    if ok:
        messages.append("all frozen inputs match the protocol")
    return VerifyResult(ok=ok, messages=messages)


def load_frozen_user_prompt(frozen: FrozenMatch, condition: Condition) -> tuple[str, str]:
    """Return UTF-8 user prompt text and its SHA-256 after hash verification."""
    if condition == "control_id_pool_v1":
        context = MatchCoachingContext.model_validate_json(
            frozen.context_path.read_bytes()
        )
        text = serialize_coach_payload(context, "id_pool_v1")
        digest = sha256_text(text)
        expected = frozen.control_user_prompt_sha256
    else:
        data = frozen.candidate_path.read_bytes()
        digest = sha256_bytes(data)
        expected = frozen.candidate_user_prompt_sha256
        text = data.decode("utf-8")
    if digest != expected:
        raise ValueError(
            f"{frozen.match_id} {condition}: prompt hash {digest} != {expected}"
        )
    return text, digest


def prepare_arm(match_id: MatchId, condition: Condition) -> PilotExecutionRecord:
    """Write frozen user prompt bytes. No provider call."""
    frozen = FROZEN_MATCHES[match_id]
    out = run_dir(match_id, condition)
    out.mkdir(parents=True, exist_ok=True)
    user_prompt, user_hash = load_frozen_user_prompt(frozen, condition)
    user_bytes = user_prompt.encode("utf-8")
    (out / USER_PROMPT_FILENAME).write_bytes(user_bytes)
    config_hash = sha256_bytes(CONFIG_PATH.read_bytes())
    return PilotExecutionRecord(
        match_id=match_id,
        condition=condition,
        call_count=0,
        outcome="prepared",
        context_path=str(frozen.context_path.relative_to(ROOT)),
        context_sha256=frozen.context_sha256,
        user_prompt_sha256=user_hash,
        user_prompt_bytes=len(user_bytes),
        prompt_version=PROMPT_VERSION,
        config_sha256=config_hash,
        system_prompt_sha256=sha256_text(load_match_system_prompt()),
    )


def _provider_metadata(provider: LLMProvider) -> tuple[str | None, dict[str, int] | None]:
    """Read response model and token usage when the provider exposes them."""
    resp_model = getattr(provider, "last_response_model", None)
    token_usage = getattr(provider, "last_token_usage", None)
    return resp_model, token_usage


def _execution_exists(out: Path) -> bool:
    """True when a prior call wrote ``execution.json`` with call_count 1."""
    path = out / EXECUTION_FILENAME
    if not path.is_file():
        return False
    data = json.loads(path.read_text(encoding="utf-8"))
    return int(data.get("call_count", 0)) >= 1


def run_one_call(
    match_id: MatchId,
    condition: Condition,
    provider: LLMProvider,
    *,
    provider_name: str,
    model_label: str | None,
    allow_overwrite: bool = False,
) -> PilotExecutionRecord:
    """Prepare if needed, then one provider call with registry validation."""
    frozen = FROZEN_MATCHES[match_id]
    out = run_dir(match_id, condition)
    if _execution_exists(out) and not allow_overwrite:
        existing = json.loads((out / EXECUTION_FILENAME).read_text(encoding="utf-8"))
        return PilotExecutionRecord.model_validate(existing)

    record = prepare_arm(match_id, condition)
    out.mkdir(parents=True, exist_ok=True)
    user_prompt = (out / USER_PROMPT_FILENAME).read_text(encoding="utf-8")
    context = MatchCoachingContext.model_validate_json(
        frozen.context_path.read_bytes()
    )
    system_prompt = load_match_system_prompt()
    hashes = provider.input_hashes(system_prompt, user_prompt)

    try:
        raw = generate_match_coaching(
            context,
            provider,
            user_prompt=user_prompt,
            system_prompt=system_prompt,
        )
    except Exception:
        resp_model, token_usage = _provider_metadata(provider)
        failed = record.model_copy(
            update={
                "call_count": 1,
                "outcome": "provider_error",
                "provider": provider_name,
                "model": model_label,
                "prompt_hashes": hashes,
                "response_model": resp_model,
                "token_usage": token_usage,
            }
        )
        _write_execution(out, failed)
        return failed

    (out / RAW_COMPLETION_FILENAME).write_text(raw, encoding="utf-8")
    resp_model, token_usage = _provider_metadata(provider)
    validation_errors: list[str] = []
    try:
        validate_match_coaching_report(raw, context)
        outcome: PilotOutcome = "success"
        (out / REPORT_FILENAME).write_text(raw, encoding="utf-8")
    except MatchReportValidationError as exc:
        outcome = "report_invalid"
        validation_errors = [str(exc)]
        stale = out / REPORT_FILENAME
        if stale.exists():
            stale.unlink()
    finished = record.model_copy(
        update={
            "call_count": 1,
            "outcome": outcome,
            "provider": provider_name,
            "model": model_label,
            "prompt_hashes": hashes,
            "response_model": resp_model,
            "token_usage": token_usage,
            "validation_errors": validation_errors,
        }
    )
    _write_execution(out, finished)
    validation_doc: dict[str, Any] = {
        "outcome": outcome,
        "errors": validation_errors,
        "context_sha256": frozen.context_sha256,
        "user_prompt_sha256": record.user_prompt_sha256,
    }
    (out / VALIDATION_FILENAME).write_text(
        json.dumps(validation_doc, indent=2) + "\n",
        encoding="utf-8",
    )
    return finished


def prepare_all() -> list[PilotExecutionRecord]:
    """Write user prompts for every match and condition."""
    records: list[PilotExecutionRecord] = []
    for match_id in FROZEN_MATCHES:
        for condition in CONDITIONS:
            records.append(prepare_arm(match_id, condition))
    return records


def _write_execution(out: Path, record: PilotExecutionRecord) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / EXECUTION_FILENAME).write_text(
        record.model_dump_json(indent=2) + "\n",
        encoding="utf-8",
    )