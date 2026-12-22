"""Catalog type relationships and later payload citation behavior.

The map expresses how two catalog types that share a source occurrence
relate. A later payload builder must use this map. It must not treat
every catalog item as independent evidence.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RelationshipKind = Literal[
    "independent",
    "identical_alternative",
    "more_specific",
    "related_distinct",
]
PayloadBehavior = Literal[
    "may_both_be_cited",
    "select_one_canonical_item",
    "prefer_appropriate_specific_or_general_item",
]

RELATIONSHIP_PAYLOAD_BEHAVIOR: dict[RelationshipKind, PayloadBehavior] = {
    "independent": "may_both_be_cited",
    "identical_alternative": "select_one_canonical_item",
    "more_specific": "prefer_appropriate_specific_or_general_item",
    "related_distinct": "may_both_be_cited",
}


class CatalogTypeRelation(BaseModel):
    """One relationship between two catalog types."""

    model_config = ConfigDict(extra="forbid")

    left: str
    right: str
    relationship: RelationshipKind
    payload_behavior: PayloadBehavior
    canonical: str | None = None
    semantic_selection: dict[str, str] = Field(default_factory=dict)


def _relation(
    left: str,
    right: str,
    relationship: RelationshipKind,
    *,
    canonical: str | None = None,
    semantic_selection: dict[str, str] | None = None,
) -> CatalogTypeRelation:
    return CatalogTypeRelation(
        left=left,
        right=right,
        relationship=relationship,
        payload_behavior=RELATIONSHIP_PAYLOAD_BEHAVIOR[relationship],
        canonical=canonical,
        semantic_selection=semantic_selection or {},
    )


CATALOG_TYPE_RELATIONS: tuple[CatalogTypeRelation, ...] = (
    _relation(
        "living_roster_counts",
        "roster_state_duration",
        "identical_alternative",
        canonical="roster_state_duration",
        semantic_selection={
            "default": "roster_state_duration",
            "living_counts": "living_roster_counts",
        },
    ),
    _relation(
        "roster_same_class_transition",
        "roster_transition",
        "identical_alternative",
        canonical="roster_transition",
        semantic_selection={
            "default": "roster_transition",
            "same_class_change": "roster_same_class_transition",
        },
    ),
    _relation(
        "final_observed_alive_stretch",
        "alive_stretch",
        "more_specific",
        canonical="alive_stretch",
        semantic_selection={
            "default": "alive_stretch",
            "final_observed_alive": "final_observed_alive_stretch",
        },
    ),
    _relation(
        "alive_at_match_end",
        "alive_stretch",
        "more_specific",
        canonical="alive_stretch",
        semantic_selection={
            "default": "alive_stretch",
            "alive_at_match_end": "alive_at_match_end",
        },
    ),
    _relation(
        "roster_ally_count_zero",
        "roster_state_duration",
        "more_specific",
        canonical="roster_state_duration",
        semantic_selection={
            "default": "roster_state_duration",
            "ally_count_zero": "roster_ally_count_zero",
        },
    ),
    _relation(
        "roster_opponent_count_zero",
        "roster_state_duration",
        "more_specific",
        canonical="roster_state_duration",
        semantic_selection={
            "default": "roster_state_duration",
            "opponent_count_zero": "roster_opponent_count_zero",
        },
    ),
    _relation(
        "alive_stretch",
        "no_splat_interval",
        "related_distinct",
    ),
)


def relation_for(left: str, right: str) -> CatalogTypeRelation | None:
    """Return the declared relationship for an unordered type pair."""
    wanted = {left, right}
    for relation in CATALOG_TYPE_RELATIONS:
        if {relation.left, relation.right} == wanted:
            return relation
    return None


def payload_behavior_for(left: str, right: str) -> PayloadBehavior:
    """Default unpaired types are independent and may both be cited."""
    relation = relation_for(left, right)
    if relation is None:
        return RELATIONSHIP_PAYLOAD_BEHAVIOR["independent"]
    return relation.payload_behavior


def select_catalog_type(
    left: str,
    right: str,
    *,
    statement_kind: str = "default",
) -> str:
    """Select one type for an identical or more-specific pair.

    Identical alternatives never authorize citing both items. A semantic
    selection rule may choose the non-canonical type when the statement
    is specifically about that classification.
    """
    relation = relation_for(left, right)
    if relation is None or relation.relationship == "independent":
        raise ValueError(f"{left} and {right} are independent facts")
    if relation.relationship == "related_distinct":
        raise ValueError(f"{left} and {right} may both be cited")
    selected = relation.semantic_selection.get(statement_kind)
    if selected is not None:
        return selected
    if relation.canonical is None:
        raise ValueError(f"{left}/{right} has no canonical type")
    return relation.canonical
