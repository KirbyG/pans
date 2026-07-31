import pytest

from pans.identity import (
    claim_id,
    claim_id_from_sql,
    finding_id,
    finding_id_from_sql,
    normal_form,
    parse_sql,
    table_fingerprint,
)
from pans.mining import Junction, Literal

TABLE = "spile-372020.uploads.sub_492c1d00bee3469095738c13316dd3db"


def both(column, lower, upper):
    return Literal(column=column, lower=lower, upper=upper)


def test_the_same_pair_over_the_same_table_gets_the_same_id():
    left, right = both("Protons", None, 42.0), both("SpecificHeat", 0.248, None)
    assert finding_id(TABLE, left, right) == finding_id(TABLE, left, right)


def test_the_same_pair_over_a_different_table_gets_a_different_id():
    left, right = both("Protons", None, 42.0), both("SpecificHeat", 0.248, None)
    assert finding_id(TABLE, left, right) != finding_id("p.d.other", left, right)


def test_the_same_pair_over_different_tables_has_one_claim_id():
    left, right = both("Protons", None, 42.0), both("SpecificHeat", 0.248, None)
    assert claim_id(left, right) == claim_id(left, right)
    assert finding_id(TABLE, left, right) != finding_id("p.d.other", left, right)


def test_the_id_fits_in_a_url():
    identifier = finding_id(TABLE, both("a", 1.0, None), both("b", None, 2.0))
    assert len(identifier) == 16
    assert identifier.isalnum()


def test_swapping_the_sides_is_the_same_finding():
    left, right = both("Protons", None, 42.0), both("SpecificHeat", 0.248, None)
    assert finding_id(TABLE, left, right) == finding_id(TABLE, right, left)
    assert claim_id(left, right) == claim_id(right, left)


def test_conjuncts_commute():
    a, b = both("a", 1.0, None), both("b", None, 2.0)
    forward = Junction("AND", (a, b))
    backward = Junction("AND", (b, a))
    other = both("c", 0.0, None)
    assert finding_id(TABLE, forward, other) == finding_id(TABLE, backward, other)
    assert claim_id(forward, other) == claim_id(backward, other)


def test_nesting_a_junction_of_the_same_operator_is_not_a_level():
    a, b, c = both("a", 1.0, None), both("b", None, 2.0), both("c", 3.0, None)
    nested = Junction("AND", (Junction("AND", (a, b)), c))
    flat = Junction("AND", (a, b, c))
    assert finding_id(TABLE, nested, flat) == finding_id(TABLE, flat, flat)


def test_a_conjunct_repeated_is_a_conjunct():
    a, b = both("a", 1.0, None), both("b", None, 2.0)
    assert finding_id(TABLE, Junction("AND", (a, b, a)), b) == finding_id(
        TABLE, Junction("AND", (a, b)), b
    )
    assert claim_id(Junction("AND", (a, b, a)), b) == claim_id(Junction("AND", (a, b)), b)


def test_two_bounds_on_a_column_are_one_interval():
    """The two spellings emit identical SQL, so they must digest identically."""
    split = Junction("AND", (both("a", 1.0, None), both("a", None, 3.0)))
    whole = both("a", 1.0, 3.0)
    other = both("b", 0.0, None)
    assert finding_id(TABLE, split, other) == finding_id(TABLE, whole, other)
    assert claim_id(split, other) == claim_id(whole, other)


def test_an_integer_bound_and_a_float_bound_are_one_bound():
    assert finding_id(TABLE, both("a", 1, None), both("b", None, 2)) == finding_id(
        TABLE, both("a", 1.0, None), both("b", None, 2.0)
    )


def test_a_different_threshold_is_a_different_finding():
    assert finding_id(TABLE, both("a", 1.0, None), both("b", None, 2.0)) != finding_id(
        TABLE, both("a", 1.5, None), both("b", None, 2.0)
    )


def test_and_and_or_over_the_same_parts_are_different_findings():
    a, b = both("a", 1.0, None), both("b", None, 2.0)
    other = both("c", 0.0, None)
    assert finding_id(TABLE, Junction("AND", (a, b)), other) != finding_id(
        TABLE, Junction("OR", (a, b)), other
    )


def test_disjoined_intervals_on_one_column_are_left_alone():
    """A union of intervals is not in general an interval, so OR does not merge."""
    disjoined = Junction("OR", (both("a", 1.0, 2.0), both("a", 5.0, 6.0)))
    other = both("b", 0.0, None)
    assert finding_id(TABLE, disjoined, other) != finding_id(TABLE, both("a", 1.0, 6.0), other)


def test_the_normal_form_is_printable_so_a_disagreement_can_say_why():
    form = normal_form(TABLE, both("a", 1.0, None), both("b", None, 2.0))
    assert TABLE in form
    assert '"a"[1.0,]' in form
    assert '"b"[,2.0]' in form


# The parser exists so that findings already written as SQL can be given ids
# without re-mining them. These are the tests that make a second route to an
# identifier worth trusting.


@pytest.mark.parametrize(
    "description",
    [
        Literal(column="Protons", upper=42.0),
        Literal(column="SpecificHeat", lower=0.248),
        Literal(column="Density", lower=1.5, upper=3.0),
        Literal(column="Group"),
        Junction("AND", (Literal(column="a", lower=1.0), Literal(column="b", upper=2.0))),
        Junction("OR", (Literal(column="a", lower=1.0), Literal(column="b", upper=2.0))),
        Junction(
            "AND",
            (
                Junction("OR", (Literal(column="a", lower=1.0), Literal(column="b", upper=2.0))),
                Literal(column="c", lower=0.0, upper=9.0),
            ),
        ),
        Junction(
            "OR",
            (
                Junction("AND", (Literal(column="a", lower=1.0), Literal(column="b", upper=2.0))),
                Literal(column="c", lower=0.0),
            ),
        ),
    ],
)
def test_the_id_read_back_out_of_the_sql_is_the_id_the_description_had(description):
    other = Literal(column="z", lower=0.0)
    assert finding_id_from_sql(TABLE, description.to_sql(), other.to_sql()) == finding_id(
        TABLE, description, other
    )
    assert claim_id_from_sql(description.to_sql(), other.to_sql()) == claim_id(description, other)


def test_table_fingerprint_is_stable_under_column_reordering_and_duplicates():
    assert table_fingerprint(["a", "b", "a"], 118) == table_fingerprint(["b", "a"], 118)


def test_table_fingerprint_changes_when_the_row_count_changes():
    assert table_fingerprint(["a", "b"], 118) != table_fingerprint(["a", "b"], 119)


def test_table_fingerprint_is_absent_when_columns_are_absent():
    assert table_fingerprint([], 118) is None


def test_a_quoted_column_name_containing_an_operator_survives_the_parser():
    """Backticks are what makes such a name legal, so the split must respect them."""
    awkward = Literal(column="A AND B", lower=1.0)
    other = Literal(column="z", upper=2.0)
    assert finding_id_from_sql(TABLE, awkward.to_sql(), other.to_sql()) == finding_id(
        TABLE, awkward, other
    )


def test_the_quoting_a_release_added_does_not_rename_a_finding():
    """0.2.7 began backticking column names. The 2,300 findings written before
    it name their columns bare, and they are the same findings."""
    bare = ("body_longevity_yr <= 65.0", "body_clutch_max >= 4.0")
    quoted = ("`body_longevity_yr` <= 65.0", "`body_clutch_max` >= 4.0")
    assert finding_id_from_sql(TABLE, *bare) == finding_id_from_sql(TABLE, *quoted)


def test_a_bound_in_scientific_notation_parses():
    assert parse_sql("`a` >= 1e-05") == Literal(column="a", lower=1e-05)
    assert parse_sql("a <= -2.5E+3") == Literal(column="a", upper=-2500.0)


def test_a_null_test_parses_back_to_a_literal_with_no_bounds():
    assert parse_sql("`Group` IS NOT NULL") == Literal(column="Group")


def test_a_statement_this_package_did_not_emit_is_refused_rather_than_guessed_at():
    for clause in ("`a` LIKE 'x%'", "DROP TABLE t", "`a` >= ", "(`a` >= 1.0"):
        with pytest.raises(ValueError):
            parse_sql(clause)
