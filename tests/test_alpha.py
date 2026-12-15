import pytest

from pans import alpha


@pytest.mark.parametrize(
    "columns,cost", [(2, 1), (50, 1), (51, 2), (100, 2), (101, 3), (150, 3), (151, 5), (185, 5)]
)
def test_approved_tiers(columns, cost):
    assert alpha.price(columns) == cost


@pytest.mark.parametrize("columns", [0, 1, 186])
def test_reject_outside_mining_limits(columns):
    with pytest.raises(ValueError):
        alpha.price(columns)


def test_translation_preserves_grouping():
    assert alpha.translation("(`x` >= 2 AND `x` <= 5) OR `y` >= 7") == (
        "((x is at least 2.0 and x is at most 5.0) or y is at least 7.0)"
    )


def test_missing_terms_fail_closed(monkeypatch):
    class Missing:
        def collection(self, name):
            return self

        def document(self, name):
            return self

        def get(self):
            return self

        def to_dict(self):
            return {"billing": "held"}

    with pytest.raises(ValueError, match="reservation"):
        alpha.reservation(Missing(), "uid")
