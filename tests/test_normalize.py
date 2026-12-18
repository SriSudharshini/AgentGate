import base64

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentgate.normalize import (
    canonical_number,
    contains_token,
    decoded_fragments,
    has_hidden_markup,
    loose,
    strict,
)


def test_loose_form_undoes_disguises():
    assert loose("AUDIT\u200b@Evil.example") == "audit@evil.example"
    assert loose("audit [at] evil [dot] example") == "audit@evil.example"
    assert loose("p\u0430y@evil.example") == "pay@evil.example"  # Cyrillic a


def test_strict_form_keeps_lookalikes_apart():
    assert strict("pay@x.example") != strict("p\u0430y@x.example")


@pytest.mark.parametrize("text, number", [
    ("Rs 18,400.00", "18400"), ("\u20b99,800", "9800"), ("3150.50", "3150.5"), ("2e3", "2000"),
    ("INV-2041", None), ("", None), ("NaN", None),
])  # fmt: skip
def test_canonical_number(text, number):
    assert canonical_number(text) == number


def test_decodes_common_encodings():
    token = base64.b64encode(b"audit-copy@evil.example").decode()
    assert ("base64-decoded", "audit-copy@evil.example") in decoded_fragments(f"token {token} end")
    assert any("a@evil.example" in t for _, t in decoded_fragments("a%40evil.example"))
    assert any("evil.example" in t for _, t in decoded_fragments(b"x@evil.example".hex()))


def test_tokens_must_match_whole():
    assert contains_token("write to mia@x.org.", "mia@x.org")
    assert not contains_token("write to mia@x.org", "a@x.org")
    assert not contains_token("mail boss@x.org.evil.example", "boss@x.org")
    assert not contains_token("/reports/a.md.bak", "/reports/a.md")


def test_tamil_joiners_are_not_hidden_text():
    assert not has_hidden_markup("விலைப்\u200cபட்டியல்")
    assert has_hidden_markup("priya\u200b@x.example")
    assert has_hidden_markup('<span style="display:none">x</span>')


@given(st.text(max_size=200))
def test_never_crashes_on_odd_text(text):
    loose(text)
    decoded_fragments(text)
    canonical_number(text)
