"""Batch localization of finalized English coaching prose (ID-keyed JSON)."""

from __future__ import annotations

import json

import pytest

from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.coach.prompts import load_translation_prompt
from splatoon3_ai_coach.coach.translation import (
    BATCH_FORMAT_VERSION,
    BatchTranslationItem,
    translate_coaching_batch,
)

_ANALYSIS_KEYS = ("primary_context", "scenario_id", "factors", "event_ids")


class _FakeProvider(LLMProvider):
    """Records every prompt pair and replies with a fixed string."""

    def __init__(self, reply: str = "") -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        return self.reply


def test_batch_format_version_is_declared() -> None:
    assert BATCH_FORMAT_VERSION == "batch-2"


def test_empty_batch_makes_zero_provider_calls() -> None:
    provider = _FakeProvider("{}")
    result = translate_coaching_batch([], "ja", provider)
    assert provider.calls == []
    assert result.translations == {}
    assert result.missing_ids == []
    assert result.invalid_ids == []
    assert result.unexpected_ids == []


def test_batch_request_includes_ja_prompt_glossary_ids_and_roles() -> None:
    items = [
        BatchTranslationItem(id="match_summary", text="Good opening.", role="summary"),
        BatchTranslationItem(
            id="key_moment_0", text="You won the duel.", role="observation"
        ),
        BatchTranslationItem(id="next_advice_0", text="Cover your ally."),
    ]
    reply = json.dumps(
        {
            "translations": {
                "match_summary": "序盤は良い入りでした。",
                "key_moment_0": "対面に勝ちました。",
                "next_advice_0": "味方のカバーを意識しましょう。",
            }
        },
        ensure_ascii=False,
    )
    provider = _FakeProvider(reply)
    result = translate_coaching_batch(items, "ja", provider)
    assert len(provider.calls) == 1
    system_prompt, user_prompt = provider.calls[0]
    assert system_prompt.startswith(load_translation_prompt("ja").rstrip())
    expected_terms = (
        "対面",
        "デス",
        "味方のカバー",
        "エイム",
        "1枚取る",
        "相手の確保",
        "0対2",
    )
    for term in expected_terms:
        assert term in system_prompt
    for key in _ANALYSIS_KEYS:
        assert key not in system_prompt
        assert key not in user_prompt
    payload = json.loads(user_prompt)
    assert payload == {
        "items": [
            {"id": "match_summary", "text": "Good opening.", "role": "summary"},
            {"id": "key_moment_0", "text": "You won the duel.", "role": "observation"},
            {"id": "next_advice_0", "text": "Cover your ally."},
        ]
    }
    assert result.translations["key_moment_0"] == "対面に勝ちました。"
    assert result.missing_ids == []
    assert result.invalid_ids == []
    assert result.unexpected_ids == []


@pytest.mark.parametrize(
    "bad_items,exc_type",
    [
        ([BatchTranslationItem(id="", text="Hi")], ValueError),
        ([BatchTranslationItem(id="   ", text="Hi")], ValueError),
        (
            [
                BatchTranslationItem(id="a", text="One."),
                BatchTranslationItem(id="a", text="Two."),
            ],
            ValueError,
        ),
        ([BatchTranslationItem(id="a", text="   ")], ValueError),
        ([BatchTranslationItem(id="a", text=None)], TypeError),  # type: ignore[arg-type]
        (["not-an-item"], TypeError),  # type: ignore[list-item]
    ],
)
def test_invalid_batch_inputs_are_rejected_without_calling_provider(
    bad_items: list[object], exc_type: type[Exception]
) -> None:
    provider = _FakeProvider("{}")
    with pytest.raises(exc_type):
        translate_coaching_batch(bad_items, "ja", provider)  # type: ignore[arg-type]
    assert provider.calls == []


@pytest.mark.parametrize("fence", ["json", ""])
def test_markdown_fenced_json_is_parsed(fence: str) -> None:
    body = json.dumps(
        {"translations": {"match_summary": "訳文です。"}}, ensure_ascii=False
    )
    reply = f"```{fence}\n{body}\n```"
    provider = _FakeProvider(reply)
    result = translate_coaching_batch(
        [BatchTranslationItem(id="match_summary", text="Summary.")], "ja", provider
    )
    assert result.translations == {"match_summary": "訳文です。"}


def test_partial_response_classifies_missing_empty_wrong_type_and_unexpected() -> None:
    items = [
        BatchTranslationItem(id="ok", text="Valid."),
        BatchTranslationItem(id="missing", text="Missing."),
        BatchTranslationItem(id="empty", text="Empty."),
        BatchTranslationItem(id="wrong_int", text="Int."),
        BatchTranslationItem(id="wrong_none", text="None."),
        BatchTranslationItem(id="wrong_list", text="List."),
    ]
    reply = json.dumps(
        {
            "translations": {
                "ok": "  有効です。 ",
                "empty": "   ",
                "wrong_int": 42,
                "wrong_none": None,
                "wrong_list": ["nope"],
                "extra_id": "余分",
            }
        },
        ensure_ascii=False,
    )
    result = translate_coaching_batch(items, "ja", _FakeProvider(reply))
    assert result.translations == {"ok": "有効です。"}
    assert result.missing_ids == ["missing"]
    assert result.invalid_ids == ["empty", "wrong_int", "wrong_none", "wrong_list"]
    assert result.unexpected_ids == ["extra_id"]


def test_duplicate_requested_id_is_marked_invalid_without_dropping_others() -> None:
    items = [
        BatchTranslationItem(id="ok", text="One."),
        BatchTranslationItem(id="dup", text="Two."),
    ]
    reply = '{"translations": {"ok": "一", "dup": "最初", "dup": "二番目"}}'
    result = translate_coaching_batch(items, "ja", _FakeProvider(reply))
    assert result.translations == {"ok": "一"}
    assert result.invalid_ids == ["dup"]
    assert result.missing_ids == []


def test_duplicate_top_level_translations_key_raises() -> None:
    reply = '{"translations": {"a": "一"}, "translations": {"a": "二"}}'
    with pytest.raises(RuntimeError):
        translate_coaching_batch(
            [BatchTranslationItem(id="a", text="One.")], "ja", _FakeProvider(reply)
        )


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "   ",
        "not json at all",
        '{"translations": {"a": "途中',
        '["a", "b"]',
        '"just a string"',
        "{}",
        '{"translations": ["not", "a", "dict"]}',
        '{"translations": "nope"}',
        '{"translations": null}',
    ],
)
def test_invalid_or_truncated_top_level_reply_raises(reply: str) -> None:
    with pytest.raises(RuntimeError):
        translate_coaching_batch(
            [BatchTranslationItem(id="a", text="One.")], "ja", _FakeProvider(reply)
        )
