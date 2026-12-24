"""Shadow execution for one whole-match coaching run.

The default path writes the context and does not call a provider. ``--call-llm``
uses the existing one-call function and writes a report only after validation.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from loguru import logger
from pydantic import BaseModel, ConfigDict, model_validator

from splatoon3_ai_coach.analysis.timeline.build import (
    TimelineBuildError,
    serialize_match_timeline,
)
from splatoon3_ai_coach.analysis.timeline.models import (
    CompactTimelinePayload,
    MatchTimeline,
)
from splatoon3_ai_coach.analysis.timeline.payload_compiler import (
    TimelinePayloadError,
    serialize_timeline_payload,
)
from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.coach.match_coaching import (
    MatchPromptVersionError,
    generate_match_coaching,
)
from splatoon3_ai_coach.coach.match_context import (
    PROMPT_VERSION,
    EvidenceGameClock,
    MatchCoachingContext,
)
from splatoon3_ai_coach.coach.match_context_build import (
    build_match_coaching_context,
    canonical_json_bytes,
    serialize_match_coaching_context,
)
from splatoon3_ai_coach.coach.match_diagnostics import (
    DiagnosticRejection,
    DiagnosticStoreError,
    classify_validation_error,
    cleanup_diagnostics_best_effort,
    persist_invalid_report_best_effort,
    persist_partial_report_best_effort,
    sanitized_validation_log,
)
from splatoon3_ai_coach.coach.match_payload import (
    IdPoolPayloadError,
    PayloadFormat,
    serialize_coach_payload,
)
from splatoon3_ai_coach.coach.match_report import (
    MatchReportClaimRejection,
    MatchReportValidationError,
    validate_match_coaching_report_for_publication,
)
from splatoon3_ai_coach.coach.match_timeline import (
    TIMELINE_FILENAME,
    TIMELINE_PROMPT_VERSION,
    build_match_timeline_with_context,
    build_timeline_validation_context,
)
from splatoon3_ai_coach.coach.prompts import (
    load_match_system_prompt,
    load_match_timeline_system_prompt,
)

COACH_MATCH_DIRNAME = "coach_match"
CONTEXT_FILENAME = "context.json"
REPORT_FILENAME = "report.json"
EXECUTION_FILENAME = "execution.json"

MatchOutcome = Literal[
    "success",
    "report_partial",
    "provider_error",
    "report_invalid",
    "prompt_version_mismatch",
    "payload_invalid",
]


class MatchExecutionRecord(BaseModel):
    """One shadow run. It stores no prompt body and no exception text."""

    model_config = ConfigDict(extra="forbid")

    prompt_version: str
    prompt_hashes: dict[str, str] | None
    model: str | None
    call_count: int
    outcome: MatchOutcome
    provider: str | None = None
    context_sha256: str | None = None
    payload_format: PayloadFormat = "original_v1"
    payload_sha256: str | None = None
    payload_bytes: int | None = None
    timeline_sha256: str | None = None
    response_model: str | None = None
    token_usage: dict[str, int] | None = None
    accepted_claim_count: int | None = None
    rejected_claim_count: int | None = None
    report_sha256: str | None = None
    diagnostic_capture_id: str | None = None

    @model_validator(mode="after")
    def _partial_metadata_is_complete(self) -> MatchExecutionRecord:
        if self.outcome != "report_partial":
            return self
        if (
            self.accepted_claim_count is None
            or self.accepted_claim_count <= 0
            or self.rejected_claim_count is None
            or self.rejected_claim_count <= 0
            or self.report_sha256 is None
        ):
            raise ValueError("report_partial requires normalized claim metadata")
        if len(self.report_sha256) != 64 or any(
            char not in "0123456789abcdef" for char in self.report_sha256
        ):
            raise ValueError("report_partial report_sha256 must be lowercase SHA-256")
        return self


def run_coach_match(
    analysis_dir: Path,
    *,
    call_llm: bool,
    provider: LLMProvider | None = None,
    provider_name: str | None = None,
    model: str | None = None,
    min_usable_confidence: float | None = None,
    game_clock_max_lookup_gap_seconds: float | None = None,
    death_timestamp_tolerance_seconds: int | None = None,
    payload_format: PayloadFormat = "original_v1",
    diagnostic_root: Path | None = None,
) -> MatchExecutionRecord:
    """Write ``coach_match`` for one stored analysis.

    A context-build failure leaves the directory untouched. A provider,
    validation, or payload-encoding failure replaces ``execution.json`` and
    leaves ``report.json`` unread. Timer settings come from the loaded
    AppConfig when omitted. ``diagnostic_root`` is injected by the local CLI;
    omitted roots skip diagnostic persistence.
    """
    cleanup_diagnostics_best_effort(diagnostic_root)
    context = build_match_coaching_context(
        analysis_dir,
        min_usable_confidence=min_usable_confidence,
        game_clock_max_lookup_gap_seconds=game_clock_max_lookup_gap_seconds,
    )
    out_dir = Path(analysis_dir) / COACH_MATCH_DIRNAME
    out_dir.mkdir(parents=True, exist_ok=True)
    context_bytes = serialize_match_coaching_context(context).encode("utf-8")
    context_sha256 = hashlib.sha256(context_bytes).hexdigest()
    _replace(out_dir / CONTEXT_FILENAME, context_bytes)
    timeline: MatchTimeline | None = None
    timeline_payload: CompactTimelinePayload | None = None
    timeline_sha256: str | None = None
    active_prompt_version = context.prompt_version
    if payload_format == "timeline_v1":
        active_prompt_version = TIMELINE_PROMPT_VERSION
        try:
            timeline, timeline_payload = build_match_timeline_with_context(
                analysis_dir,
                context,
                min_usable_confidence=min_usable_confidence,
                game_clock_max_lookup_gap_seconds=game_clock_max_lookup_gap_seconds,
            )
            timeline_bytes = serialize_match_timeline(timeline).encode("utf-8")
            timeline_sha256 = hashlib.sha256(timeline_bytes).hexdigest()
            _replace(out_dir / TIMELINE_FILENAME, timeline_bytes)
        except (TimelineBuildError, TimelinePayloadError):
            return _commit(
                out_dir,
                _payload_invalid_record(
                    active_prompt_version,
                    payload_format,
                    model=(
                        _model_label(provider, model) if provider is not None else model
                    ),
                    provider_name=provider_name,
                    context_sha256=context_sha256,
                ),
            )
    if not call_llm:
        return _commit(
            out_dir,
            _idle_record(
                active_prompt_version,
                payload_format,
                context_sha256,
                timeline_sha256=timeline_sha256,
            ),
        )
    if provider is None:
        raise ValueError("call_llm requires a provider")
    return _call_once(
        out_dir,
        context,
        provider,
        model,
        payload_format,
        provider_name=provider_name,
        context_sha256=context_sha256,
        timeline=timeline,
        timeline_payload=timeline_payload,
        timeline_sha256=timeline_sha256,
        diagnostic_root=diagnostic_root,
        analysis_dir=Path(analysis_dir),
        death_timestamp_tolerance_seconds=death_timestamp_tolerance_seconds,
    )


def _idle_record(
    prompt_version: str,
    payload_format: PayloadFormat,
    context_sha256: str,
    *,
    timeline_sha256: str | None = None,
) -> MatchExecutionRecord:
    return _record(
        prompt_version,
        prompt_hashes=None,
        model=None,
        call_count=0,
        payload_format=payload_format,
        context_sha256=context_sha256,
        timeline_sha256=timeline_sha256,
    )


def _payload_invalid_record(
    prompt_version: str,
    payload_format: PayloadFormat,
    *,
    model: str | None,
    provider_name: str | None,
    context_sha256: str,
) -> MatchExecutionRecord:
    """An encoding failure. The provider was not called."""
    return _record(
        prompt_version,
        prompt_hashes=None,
        model=model,
        call_count=0,
        outcome="payload_invalid",
        payload_format=payload_format,
        provider=provider_name,
        context_sha256=context_sha256,
    )


def _mismatch_record(
    prompt_version: str, payload_format: PayloadFormat
) -> MatchExecutionRecord:
    return _record(
        prompt_version,
        prompt_hashes=None,
        model=None,
        call_count=0,
        outcome="prompt_version_mismatch",
        payload_format=payload_format,
    )


def _call_once(
    out_dir: Path,
    context: MatchCoachingContext,
    provider: LLMProvider,
    model: str | None,
    payload_format: PayloadFormat,
    *,
    provider_name: str | None,
    context_sha256: str,
    timeline: MatchTimeline | None = None,
    timeline_payload: CompactTimelinePayload | None = None,
    timeline_sha256: str | None = None,
    diagnostic_root: Path | None = None,
    analysis_dir: Path | None = None,
    death_timestamp_tolerance_seconds: int | None = None,
) -> MatchExecutionRecord:
    use_timeline = payload_format == "timeline_v1"
    active_prompt_version = (
        TIMELINE_PROMPT_VERSION if use_timeline else context.prompt_version
    )
    if not use_timeline and context.prompt_version != PROMPT_VERSION:
        return _commit(
            out_dir,
            _mismatch_record(context.prompt_version, payload_format),
        )
    try:
        if use_timeline:
            if timeline is None or timeline_payload is None:
                raise TimelinePayloadError("timeline payload was not compiled")
            user_prompt = serialize_timeline_payload(timeline_payload)
            system_prompt = load_match_timeline_system_prompt()
        else:
            user_prompt = serialize_coach_payload(context, payload_format)
            system_prompt = load_match_system_prompt()
    except (IdPoolPayloadError, TimelinePayloadError):
        return _commit(
            out_dir,
            _payload_invalid_record(
                active_prompt_version,
                payload_format,
                model=_model_label(provider, model),
                provider_name=provider_name,
                context_sha256=context_sha256,
            ),
        )
    user_bytes = user_prompt.encode("utf-8")
    user_sha256 = hashlib.sha256(user_bytes).hexdigest()
    hashes = provider.input_hashes(system_prompt, user_prompt)
    label = _model_label(provider, model)
    try:
        raw = generate_match_coaching(
            context,
            provider,
            user_prompt=user_prompt,
            system_prompt=system_prompt if use_timeline else None,
        )
    except MatchPromptVersionError:
        return _commit(
            out_dir,
            _mismatch_record(active_prompt_version, payload_format),
        )
    except Exception:
        resp_model, token_usage = _provider_response_metadata(provider)
        return _commit(
            out_dir,
            _record(
                active_prompt_version,
                prompt_hashes=hashes,
                model=label,
                call_count=1,
                outcome="provider_error",
                payload_format=payload_format,
                payload_sha256=user_sha256,
                payload_bytes=len(user_bytes),
                provider=provider_name,
                context_sha256=context_sha256,
                timeline_sha256=timeline_sha256,
                response_model=resp_model,
                token_usage=token_usage,
            ),
        )
    resp_model, token_usage = _provider_response_metadata(provider)
    return _accept_or_keep(
        out_dir,
        context,
        raw,
        hashes,
        label,
        payload_format,
        user_sha256,
        len(user_bytes),
        provider_name=provider_name,
        context_sha256=context_sha256,
        prompt_version=active_prompt_version,
        timeline=timeline,
        timeline_sha256=timeline_sha256,
        response_model=resp_model,
        token_usage=token_usage,
        diagnostic_root=diagnostic_root,
        analysis_dir=analysis_dir,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        death_timestamp_tolerance_seconds=death_timestamp_tolerance_seconds,
    )


def _accept_or_keep(
    out_dir: Path,
    context: MatchCoachingContext,
    raw: str,
    hashes: dict[str, str],
    label: str | None,
    payload_format: PayloadFormat,
    payload_sha256: str,
    payload_bytes: int,
    *,
    provider_name: str | None,
    context_sha256: str,
    prompt_version: str | None = None,
    timeline: MatchTimeline | None = None,
    timeline_sha256: str | None = None,
    response_model: str | None = None,
    token_usage: dict[str, int] | None = None,
    diagnostic_root: Path | None = None,
    analysis_dir: Path | None = None,
    system_prompt: str | None = None,
    user_prompt: str | None = None,
    death_timestamp_tolerance_seconds: int | None = None,
) -> MatchExecutionRecord:
    val_context = context
    alias_durations: dict[str, list[float]] | None = None
    alias_end_clocks: dict[str, list[EvidenceGameClock]] | None = None
    if payload_format == "timeline_v1" and timeline is not None:
        val_context, alias_durations, alias_end_clocks = (
            build_timeline_validation_context(timeline, context)
        )
    validation = validate_match_coaching_report_for_publication(
        raw,
        val_context,
        alias_durations=alias_durations,
        alias_end_clocks=alias_end_clocks,
        death_timestamp_tolerance_seconds=death_timestamp_tolerance_seconds,
    )
    outcome: MatchOutcome = validation.outcome
    rejection = None
    partial_rejections: list[DiagnosticRejection] = []
    diagnostic_capture_id = None
    report_bytes = None
    if outcome == "report_invalid":
        assert validation.fatal_error is not None
        rejection = _log_invalid_report(validation.fatal_error)
        if rejection is not None:
            diagnostic_capture_id = persist_invalid_report_best_effort(
                diagnostic_root,
                analysis_dir=analysis_dir or out_dir.parent,
                raw=raw,
                analysis_id=context.analysis_id,
                payload_format=payload_format,
                prompt_version=(
                    context.prompt_version if prompt_version is None else prompt_version
                ),
                prompt_hashes=hashes,
                provider=provider_name,
                model=label,
                rejection=rejection,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
    else:
        assert validation.report is not None
        report_bytes = (
            raw.encode("utf-8")
            if outcome == "success"
            else _serialized_report_bytes(validation.report)
        )
        _replace(out_dir / REPORT_FILENAME, report_bytes)
        if outcome == "report_partial":
            partial_rejections = _log_partial_rejections(validation.rejections)
            diagnostic_capture_id = persist_partial_report_best_effort(
                diagnostic_root,
                analysis_dir=analysis_dir or out_dir.parent,
                raw=raw,
                analysis_id=context.analysis_id,
                payload_format=payload_format,
                prompt_version=(
                    context.prompt_version if prompt_version is None else prompt_version
                ),
                prompt_hashes=hashes,
                provider=provider_name,
                model=label,
                rejections=partial_rejections,
                accepted_claim_count=validation.accepted_claim_count,
                report_sha256=hashlib.sha256(report_bytes).hexdigest(),
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
    record = _commit(
        out_dir,
        _record(
            context.prompt_version if prompt_version is None else prompt_version,
            prompt_hashes=hashes,
            model=label,
            call_count=1,
            outcome=outcome,
            payload_format=payload_format,
            payload_sha256=payload_sha256,
            payload_bytes=payload_bytes,
            provider=provider_name,
            context_sha256=context_sha256,
            timeline_sha256=timeline_sha256,
            response_model=response_model,
            token_usage=token_usage,
            accepted_claim_count=validation.accepted_claim_count,
            rejected_claim_count=len(validation.rejections),
            report_sha256=(
                None
                if report_bytes is None
                else hashlib.sha256(report_bytes).hexdigest()
            ),
            diagnostic_capture_id=diagnostic_capture_id,
        ),
    )
    return record


def _log_invalid_report(
    exc: MatchReportValidationError,
) -> DiagnosticRejection | None:
    """Log a sanitized rejection. Mapping failure still leaves the report invalid."""
    try:
        rejection = classify_validation_error(exc)
    except DiagnosticStoreError:
        logger.warning("match report invalid: reason=unmapped_validation_reason")
        return None
    logger.warning("{}", sanitized_validation_log(rejection))
    return rejection


def _log_partial_rejections(
    rejections: tuple[MatchReportClaimRejection, ...],
) -> list[DiagnosticRejection]:
    """Log every withheld claim without emitting its player-facing prose."""
    diagnostics: list[DiagnosticRejection] = []
    for rejection in rejections:
        try:
            diagnostic = classify_validation_error(rejection.error)
        except DiagnosticStoreError:
            logger.warning(
                "match report partial rejection: reason=unmapped_validation_reason; "
                "statement={}; sentence_index={}",
                rejection.statement_site,
                rejection.sentence_index,
            )
            continue
        diagnostic = diagnostic.model_copy(
            update={
                "statement_site": rejection.statement_site,
                "sentence_index": rejection.sentence_index,
            }
        )
        logger.warning(
            "{}; sentence_index={}",
            sanitized_validation_log(diagnostic).replace(
                "match report invalid", "match report partial rejection"
            ),
            rejection.sentence_index,
        )
        diagnostics.append(diagnostic)
    return diagnostics


def _serialized_report_bytes(report) -> bytes:
    """Canonical bytes for a normalized partial report."""
    return (report.model_dump_json(indent=2) + "\n").encode("utf-8")


def _provider_response_metadata(
    provider: LLMProvider,
) -> tuple[str | None, dict[str, int] | None]:
    raw_model = getattr(provider, "last_response_model", None)
    resp_model = (
        raw_model if isinstance(raw_model, str) and raw_model.strip() else None
    )
    raw_usage = getattr(provider, "last_usage", None)
    usage: dict[str, int] | None = None
    if isinstance(raw_usage, dict):
        cleaned = {
            k: v
            for k, v in raw_usage.items()
            if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
        }
        usage = cleaned or None
    return resp_model, usage


def _model_label(provider: LLMProvider, model: str | None) -> str | None:
    if model is not None:
        return model
    value = getattr(provider, "model", None)
    return value if isinstance(value, str) else None


def _record(
    prompt_version: str,
    *,
    prompt_hashes: dict[str, str] | None,
    model: str | None,
    call_count: int,
    outcome: MatchOutcome = "success",
    payload_format: PayloadFormat = "original_v1",
    payload_sha256: str | None = None,
    payload_bytes: int | None = None,
    provider: str | None = None,
    context_sha256: str | None = None,
    timeline_sha256: str | None = None,
    response_model: str | None = None,
    token_usage: dict[str, int] | None = None,
    accepted_claim_count: int | None = None,
    rejected_claim_count: int | None = None,
    report_sha256: str | None = None,
    diagnostic_capture_id: str | None = None,
) -> MatchExecutionRecord:
    return MatchExecutionRecord(
        prompt_version=prompt_version,
        prompt_hashes=prompt_hashes,
        model=model,
        call_count=call_count,
        outcome=outcome,
        payload_format=payload_format,
        payload_sha256=payload_sha256,
        payload_bytes=payload_bytes,
        provider=provider,
        context_sha256=context_sha256,
        timeline_sha256=timeline_sha256,
        response_model=response_model,
        token_usage=token_usage,
        accepted_claim_count=accepted_claim_count,
        rejected_claim_count=rejected_claim_count,
        report_sha256=report_sha256,
        diagnostic_capture_id=diagnostic_capture_id,
    )


def _commit(out_dir: Path, record: MatchExecutionRecord) -> MatchExecutionRecord:
    payload = record.model_dump(mode="json", exclude_none=False)
    _replace(out_dir / EXECUTION_FILENAME, canonical_json_bytes(payload))
    return record


def _replace(path: Path, payload: bytes) -> None:
    temporary = path.parent / f".{path.name}.tmp"
    temporary.write_bytes(payload)
    temporary.replace(path)
