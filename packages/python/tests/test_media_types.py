from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from marimo_export import is_text, negotiate

_CASES = json.loads(
    (Path(__file__).resolve().parents[3] / "protocols" / "recording" / "cases.json").read_bytes()
)
_TYPES = st.sampled_from(
    ["*/*", "application/json", "image/png", "text/plain", "application/vnd.apache.arrow.stream"]
)


@pytest.mark.parametrize("case", _CASES["negotiate"], ids=lambda case: case["name"])
def test_negotiate_chooses_the_shared_offer(case: dict[str, Any]) -> None:
    assert negotiate(case["accept"], case["offers"]) == case["chosen"]


@pytest.mark.parametrize("case", _CASES["text"], ids=lambda case: case["media_type"])
def test_is_text_follows_the_shared_text_rule(case: dict[str, Any]) -> None:
    assert is_text(case["media_type"]) is case["text"]


@given(accept=st.lists(_TYPES, unique=True), offers=st.lists(_TYPES))
def test_negotiate_chooses_the_first_offer_for_the_earliest_matching_entry(
    accept: list[str], offers: list[str]
) -> None:
    chosen = negotiate(accept, offers)
    preferences = accept or ["*/*"]
    matching = [entry for entry in preferences if entry in offers]
    if not matching:
        assert chosen is None
    else:
        assert chosen is not None
        assert offers[chosen] == matching[0]
        assert matching[0] not in offers[:chosen]


@given(offers=st.lists(_TYPES))
def test_a_wildcard_matches_only_a_display_answer(offers: list[str]) -> None:
    for accept in (["*/*"], []):
        chosen = negotiate(accept, offers)
        assert (chosen is not None) == ("*/*" in offers)
        assert chosen is None or offers[chosen] == "*/*"


@given(
    accept=st.lists(_TYPES.filter(lambda entry: entry != "*/*"), min_size=1),
    offers=st.lists(_TYPES),
)
def test_a_concrete_preference_never_selects_a_display_answer(
    accept: list[str], offers: list[str]
) -> None:
    chosen = negotiate(accept, offers)
    assert chosen is None or offers[chosen] != "*/*"


@given(accept=st.lists(_TYPES), offers=st.lists(_TYPES))
def test_negotiate_is_deterministic(accept: list[str], offers: list[str]) -> None:
    assert negotiate(accept, offers) == negotiate(tuple(accept), tuple(offers))
    assert negotiate(iter(accept), offers) == negotiate(accept, offers)
