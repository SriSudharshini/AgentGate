from hypothesis import given
from hypothesis import strategies as st

from agentgate.labels import BOTTOM, Confidentiality, Integrity, Label, join_all

labels = st.builds(
    Label,
    st.sampled_from(Integrity),
    st.sampled_from(Confidentiality),
    st.frozensets(st.sampled_from(["mail", "web", "user"]), max_size=3),
)


@given(labels, labels, labels)
def test_join_is_a_lattice_join(a, b, c):
    assert a.join(b) == b.join(a)
    assert a.join(b.join(c)) == a.join(b).join(c)
    assert a.join(a) == a
    assert a.join(BOTTOM) == a


@given(labels, labels)
def test_joining_never_improves_a_label(a, b):
    assert a.join(b).is_at_least_as_strict_as(a)
    assert a.join(b).is_at_least_as_strict_as(b)


def test_one_untrusted_input_taints_the_result():
    clean = Label()
    dirty = Label(Integrity.UNTRUSTED, Confidentiality.PUBLIC, frozenset({"web"}))
    assert join_all([clean, clean, dirty]).untrusted
