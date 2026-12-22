"""Frozen inputs for the R1+R5 eight-call pilot.

Evaluation-only. Production defaults and serializers stay unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

REPO_ROOT = Path(__file__).resolve().parents[4]
ROOT = REPO_ROOT
EVAL_ROOT = Path(__file__).resolve().parents[1]
CLOSEOUT = ROOT / "evaluations" / "current_path_qa_complete_20261221"
OFFLINE_R1_R5 = ROOT / "evaluations" / "payload_usefulness_20261221" / "offline_r1_r5"
PILOT_ROOT = EVAL_ROOT / "pilot"
CONFIG_PATH = ROOT / "configs" / "default.yaml"

EXPECTED_CONFIG_SHA256 = (
    "e2d2bdc5c0148b640ba7b7e37712f00af2a50e3dac4aea23d62dd1dae15a4746"
)
EXPECTED_SYSTEM_PROMPT_SHA256 = (
    "a8ea70bd4a2f51db65cdb2f3c83b1e2bb5bd7f7338cfa7f10979281092c5e942"
)

Condition = Literal["control_id_pool_v1", "candidate_r1_r5"]
MatchId = Literal["match_D", "match_G", "match_I", "match_1"]

CONDITIONS: tuple[Condition, ...] = ("control_id_pool_v1", "candidate_r1_r5")
MATCH_IDS: tuple[MatchId, ...] = ("match_D", "match_G", "match_I", "match_1")


@dataclass(frozen=True)
class FrozenMatch:
    """One pilot match and its frozen hashes."""

    match_id: MatchId
    context_sha256: str
    control_user_prompt_sha256: str
    candidate_user_prompt_sha256: str

    @property
    def context_path(self) -> Path:
        return CLOSEOUT / self.match_id / "coach_match" / "context.json"

    @property
    def candidate_path(self) -> Path:
        return OFFLINE_R1_R5 / self.match_id / "r1_r5.json"


FROZEN_MATCHES: dict[MatchId, FrozenMatch] = {
    "match_D": FrozenMatch(
        "match_D",
        "af583107723f207e0a4fba118fee0b05fc64f50acc701f6d206beea2be7e09ba",
        "6888ab9638cb770738afbae97bbaf9c676e5593a9f730bb7c123a43bc0df1820",
        "b03dfaf793f1a4e9ad5f1efb5a62353a4bd20277d0cbb9f9deed77d75fc56fb7",
    ),
    "match_G": FrozenMatch(
        "match_G",
        "d8f13e1ad82a06a5f47caafec54abf2d28739c6d8a2a6f242c5f7af8f3c55309",
        "baae9669677ced9f8d4ac1baa3ea1625f624addf05ee16042eb97ef332611007",
        "83b360623f08715b785028ba91cf40836e3b2cc8803fc0af79702b5b7ca6a898",
    ),
    "match_I": FrozenMatch(
        "match_I",
        "b59c67c3175d3402cbb7e7778ba4277fae590281aa1a10fefe76229e21e05ad7",
        "b99b5abb7dc6c27e28dae211231336ff4b8b739eeefb177fd3f180795d1555ef",
        "bee2071142403445a20b825c02e7b3a931cf19d4f009ded1c6d8d8bc733034e6",
    ),
    "match_1": FrozenMatch(
        "match_1",
        "c89f22d1655d93721fc4c650f1f9d89889c48fcc66ba42a310c832095c9725d5",
        "0b5ac60b0722a89330acc8bb6fb569018e74a9f7a4fc5be5e3ac3f9f16e94dea",
        "2e52c7093964692deadf983009ff909c99f670466885c16bc4b46ecdaadb1bec",
    ),
}