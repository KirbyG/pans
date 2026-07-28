"""The page has one job: let a reader check a finding rather than take it.

So the tests are about what a reader can verify from it — the rows behind the
claim, the thresholds that drew it, and the rows that could not be drawn at
all — and about it being one file that opens anywhere.
"""

import json

import pytest

from pans.page import axes, cuts, page, primary

FINDING = {
    "jaccard": 0.82,
    "both": 44,
    "left_only": 2,
    "right_only": 1,
    "neither": 170,
    "left_sql": "econ_agriculture >= 29.4 AND econ_agriculture <= 80.0",
    "right_sql": "health_physicians <= 0.386",
    "left_columns": ["econ_agriculture", "econ_gdp"],
    "right_columns": ["health_physicians"],
    "claim": "Farming economies are the places with few physicians.",
}

PRESENTED = {
    "kind": "findings",
    "headline": "Two descriptions of the same 44 countries.",
    "caveat": "Co-occurrence within one table, not cause.",
    "partition": "economic indicators against health indicators",
    "total": 288,
    "findings": [FINDING],
    "parameters": {"min_support": "0.02", "min_uncovered": "0.5"},
}

PLOT = {
    "x": "econ_agriculture",
    "y": "health_physicians",
    "plottable": 3,
    "truncated": False,
    "points": [[30.0, 0.2, "b"], [10.0, 0.9, "n"], [40.0, 0.1, "b"]],
}


def test_the_side_a_finding_leans_on_hardest_is_the_one_plotted():
    assert primary(FINDING["left_sql"], FINDING["left_columns"]) == "econ_agriculture"


def test_a_column_that_appears_in_no_atom_still_yields_an_axis():
    assert primary("", ["only_column"]) == "only_column", "a plot needs two axes regardless"


def test_both_axes_come_from_opposite_sides():
    assert axes(FINDING) == ("econ_agriculture", "health_physicians")


def test_every_threshold_on_a_plotted_column_becomes_a_rule():
    found = cuts(FINDING, "econ_agriculture", "health_physicians")

    assert found["x"] == [[">=", 29.4], ["<=", 80.0]]
    assert found["y"] == [["<=", 0.386]]


def test_thresholds_on_unplotted_columns_are_left_to_the_sql():
    assert cuts(FINDING, "econ_gdp", "health_physicians")["x"] == []


def test_the_page_is_one_file_that_fetches_nothing():
    rendered = page(PRESENTED, [PLOT])

    assert "<canvas" in rendered
    for outside in ("http://", "https://", "<link", "<img", "@import"):
        assert outside not in rendered, f"{outside} would make the page need a network"


def test_the_page_carries_no_bytes_a_stray_encoding_could_mangle():
    rendered = page({**PRESENTED, "headline": "Countries — and their physicians"}, [PLOT])

    assert rendered.isascii(), "the wrapper supplies <head>, so the page cannot declare a charset"
    assert "&#8212;" in rendered


def test_the_rows_behind_a_claim_travel_with_it():
    rendered = page(PRESENTED, [PLOT])
    payload = json.loads(rendered.split("const PLOTS=", 1)[1].split(";</script>", 1)[0])

    assert [p[2] for p in payload[0]["points"]] == ["b", "n", "b"]
    assert payload[0]["cuts"]["x"] == [], "cuts are supplied by the caller, not re-derived"


def test_rows_that_cannot_be_placed_are_counted_on_the_page():
    # 217 rows in the contingency, 3 plottable: the other 214 are missing a column.
    assert "214 are missing one and cannot appear" in page(PRESENTED, [PLOT])


def test_a_finding_claiming_most_of_what_it_could_claim_says_so():
    rendered = page(PRESENTED, [PLOT])

    assert "claims <b>67%</b>" in rendered, "two of three drawn rows are claimed by both sides"
    assert "close to describing nothing" in rendered


def test_a_finding_claiming_little_is_not_editorialised():
    quiet = {**PLOT, "points": [[1.0, 1.0, "b"], *[[float(i), 2.0, "n"] for i in range(9)]]}

    assert "close to describing nothing" not in page(PRESENTED, [quiet])


def test_a_failed_run_still_renders_a_page_rather_than_raising():
    rendered = page(
        {
            "kind": "failed",
            "headline": "The analysis did not complete.",
            "detail": "no submission document",
        }
    )

    assert "did not complete" in rendered
    assert "no submission document" in rendered


def test_a_finding_with_no_plot_keeps_its_claim_and_its_sql():
    rendered = page(PRESENTED, [])

    assert "few physicians" in rendered
    assert "health_physicians &lt;= 0.386" in rendered
    assert "<canvas" not in rendered, "an undrawn finding must not leave an empty frame"


def test_renamed_columns_are_listed_as_written_then_as_sql_names():
    rendered = page(
        PRESENTED | {"renamed": {"adt_CD11b_1": "adt_CD11b.1", "adt_CD14_1": "adt_CD14.1"}},
        [],
    )

    assert "Column names changed for SQL" in rendered
    assert "adt_CD11b.1" in rendered
    assert "adt_CD11b_1" in rendered
    assert "warehouse table holds" in rendered


def test_a_page_with_no_renamed_columns_has_no_rename_section():
    rendered = page(PRESENTED, [])

    assert "Column names changed for SQL" not in rendered


def test_sql_stays_in_the_safe_names_the_warehouse_accepts():
    finding = FINDING | {
        "left_sql": "adt_CD11b_1 >= 3.0",
        "left_columns": ["adt_CD11b_1"],
    }

    rendered = page(PRESENTED | {"findings": [finding], "renamed": {"adt_CD11b_1": "adt_CD11b.1"}})

    assert "adt_CD11b_1 &gt;= 3.0" in rendered
    assert "adt_CD11b.1 &gt;= 3.0" not in rendered


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("failed", "did not complete"),
        ("empty", "found nothing to report"),
        ("findings", "1 findings"),
    ],
)
def test_the_title_says_which_outcome_this_is(kind, expected):
    assert expected in page({**PRESENTED, "kind": kind})


def test_axes_are_found_whether_or_not_the_sql_quotes_its_columns():
    """Quoting went in after findings had already been written.

    A stored result is not re-rendered, so the page has to read both forms.
    Reading only the new one would lose every figure on every finding mined
    before the change, silently — the page would simply have no charts.
    """
    from pans.page import axes, cuts

    quoted = {
        "left_sql": "`Group` >= 4.0 AND `NumberofProtons` <= 86.0",
        "left_columns": ["Group", "NumberofProtons"],
        "right_sql": "`AtomicRadius` <= 2.2",
        "right_columns": ["AtomicRadius"],
    }
    legacy = {
        "left_sql": "Group >= 4.0 AND NumberofProtons <= 86.0",
        "left_columns": ["Group", "NumberofProtons"],
        "right_sql": "AtomicRadius <= 2.2",
        "right_columns": ["AtomicRadius"],
    }

    for finding in (quoted, legacy):
        x, y = axes(finding)
        assert (x, y) == ("Group", "AtomicRadius")
        assert cuts(finding, x, y) == {"x": [[">=", 4.0]], "y": [["<=", 2.2]]}
