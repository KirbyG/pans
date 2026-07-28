"""The report as a mail client will actually draw it.

`page` renders one self-contained file with a stylesheet and canvas plots.
None of that survives an inbox: scripts are stripped, `var()` is not
implemented, SVG is unreliable, and a remote image would mean hosting the
customer's rows behind a URL. So there is a second rendering where every rule
is inline, every colour a literal, and every figure a table of coloured cells.

The size ceiling is the other half. Gmail stops drawing at about 102 KB and
says "message clipped", which hides exactly the part a reader has not got to
yet — the later findings and the caveat underneath them.
"""

import json

from pans.page import EMAIL_INK, email_body, email_grid, email_legend

GMAIL_CLIP = 102_400


def dense(n=400):
    """Points that defeat run-length merging, which is the worst case for size."""
    return {
        "points": [[i * 1.0, (i * 7 % 53) * 1.0, "blrn"[i % 4]] for i in range(n)],
        "x": "a",
        "y": "b",
    }


def finding(rank=1, claim="a claim", jaccard=0.9):
    return {
        "rank": rank,
        "jaccard": jaccard,
        "claim": claim,
        "left_sql": "a >= 1.0",
        "right_sql": "b <= 2.0",
        "left_columns": ["a"],
        "right_columns": ["b"],
        "both": 10,
        "left_only": 1,
        "right_only": 2,
        "neither": 5,
        "key": "id",
        "source": "p.d.t",
    }


def test_a_figure_uses_nothing_an_inbox_would_strip():
    html = email_grid(dense())

    assert "<table" in html
    for construct in ("<script", "<canvas", "<svg", "var(", "<style", "position:"):
        assert construct not in html, construct


def test_a_figure_with_no_points_is_no_figure():
    assert email_grid({"points": []}) == ""
    assert email_grid({}) == ""


def test_neighbouring_cells_of_one_colour_become_one_cell():
    """Without this the grid is one element per bin and the message is clipped."""
    empty_row = {"points": [[0.0, 0.0, "b"]]}
    html = email_grid(empty_row)

    assert "colspan" in html, "a nearly empty grid must collapse into spans"


def test_a_body_stays_under_the_size_a_client_truncates_at():
    presented = {"headline": "h", "caveat": "c", "findings": [finding(i) for i in range(1, 8)]}
    html = email_body(presented, [dense() for _ in range(7)])

    assert len(html) < GMAIL_CLIP, f"{len(html)} bytes would be clipped"


def test_every_finding_survives_the_budget_even_when_its_figure_does_not():
    presented = {"headline": "h", "findings": [finding(i, claim=f"claim {i}") for i in range(1, 8)]}
    html = email_body(presented, [dense() for _ in range(7)])

    for i in range(1, 8):
        assert f"claim {i}" in html, f"finding {i} was dropped, not just its figure"
    assert "without a chart" in html


def test_the_earliest_findings_are_the_ones_that_keep_their_figures():
    presented = {"headline": "h", "findings": [finding(i, claim=f"claim {i}") for i in range(1, 8)]}
    html = email_body(presented, [dense() for _ in range(7)])

    first, last = html.index("claim 1"), html.index("claim 7")
    assert html.count("<table", 0, first) <= html.count("<table", 0, last)
    assert "<table" not in html[last:], "the tail should be the part that loses its chart"


def test_a_finding_with_no_figure_still_carries_its_claim():
    """`a + b if plot else ""` binds as `(a + b) if plot`, dropping the claim."""
    html = email_body({"headline": "h", "findings": [finding(claim="the only claim")]}, [])

    assert "the only claim" in html
    assert "Jaccard" in html


def test_the_legend_names_every_state_it_colours():
    html = email_legend()

    for colour in EMAIL_INK.values():
        assert colour in html


def test_a_real_presented_document_renders():
    """The shape the presenter actually writes, not a hand-made stub."""
    presented = json.loads(
        json.dumps(
            {
                "kind": "findings",
                "headline": "across the table",
                "caveat": "not causal",
                "partition": "bookkeeping against measured",
                "findings": [finding()],
            }
        )
    )
    html = email_body(presented, [dense()], source="p.d.t")

    assert "across the table" in html
    assert "not causal" in html
    assert "bookkeeping against measured" in html
    assert "p.d.t" in html


def test_a_legend_appears_only_when_something_it_describes_is_drawn():
    """Plots the presenter could not read arrive as empty mappings, not as none.

    Keyed on the list rather than its contents, the legend explains four
    colours that appear nowhere in the message. That is what was sent on
    2026-07-28, when every membership query was refused for want of a
    BigQuery permission.
    """
    presented = {"headline": "h", "findings": [finding()]}

    unreadable = email_body(presented, [{}])
    assert "both descriptions" not in unreadable, "nothing was drawn to explain"
    assert "<table" not in unreadable

    drawn = email_body(presented, [dense()])
    assert "both descriptions" in drawn
