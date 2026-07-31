import numpy as np
import pytest

from pans.mining import Junction, Literal, MiningParameters, Redescription


def view(**columns):
    return {name: np.array(values, dtype=float) for name, values in columns.items()}


def test_literal_bounds_are_inclusive_and_exclude_missing():
    columns = view(a=[0.0, 0.5, 1.0, np.nan])
    assert list(Literal("a", 0.5, 1.0).mask(columns)) == [False, True, True, False]
    assert list(Literal("a").mask(columns)) == [True, True, True, False]


def test_literal_sql_uses_plain_floats():
    assert Literal("bio1", 2.5, 4.0).to_sql() == "`bio1` >= 2.5 AND `bio1` <= 4.0"
    assert Literal("bio1", upper=4.0).to_sql() == "`bio1` <= 4.0"
    assert Literal("bio1").to_sql() == "`bio1` IS NOT NULL"


def test_a_column_named_after_a_keyword_still_renders_runnable_sql():
    """`Group` is a real column in the periodic table, and GROUP starts GROUP BY.

    Unquoted, this rendered into a customer's email as SQL they were told they
    could run, and BigQuery answered "Unexpected keyword GROUP".
    """
    assert Literal("Group", lower=4.0).to_sql() == "`Group` >= 4.0"
    assert Literal("Order", upper=2.0).to_sql() == "`Order` <= 2.0"


def test_junction_requires_a_real_operator_and_two_parts():
    with pytest.raises(ValueError):
        Junction("XOR", (Literal("a"), Literal("b")))
    with pytest.raises(ValueError):
        Junction("AND", (Literal("a"),))


def test_junction_parenthesizes_nested_junctions_only():
    inner = Junction("OR", (Literal("b", upper=1.0), Literal("c", lower=2.0)))
    outer = Junction("AND", (Literal("a", lower=0.0), inner))
    assert outer.to_sql() == "`a` >= 0.0 AND (`b` <= 1.0 OR `c` >= 2.0)"


def test_columns_gathers_across_the_tree():
    tree = Junction(
        "AND",
        (Literal("a"), Junction("OR", (Literal("b"), Literal("c")))),
    )
    assert tree.columns() == {"a", "b", "c"}


def redescription(left_bits, right_bits, left=None, right=None):
    return Redescription(
        left=left or Literal("a"),
        right=right or Literal("b"),
        left_extent=np.array(left_bits, dtype=bool),
        right_extent=np.array(right_bits, dtype=bool),
    )


def test_contingency_partitions_every_entity():
    red = redescription([1, 1, 0, 0], [1, 0, 1, 0])
    assert red.contingency == (1, 1, 1, 1)
    assert sum(red.contingency) == 4


def test_support_and_jaccard():
    red = redescription([1, 1, 1, 0], [0, 1, 1, 1])
    assert red.support == 2
    assert red.jaccard == 0.5


def test_jaccard_of_two_empty_extents_is_zero_not_nan():
    assert redescription([0, 0], [0, 0]).jaccard == 0.0


def test_attribute_disjointness_is_what_replaces_a_fixed_partition():
    shared = redescription([1], [1], left=Literal("a"), right=Literal("a", lower=1.0))
    assert not shared.is_attribute_disjoint()

    distinct = redescription([1], [1], left=Literal("a"), right=Literal("b"))
    assert distinct.is_attribute_disjoint()


def test_sql_carries_the_statistics_and_no_prose():
    red = redescription([1, 1, 1, 0], [0, 1, 1, 1])
    emitted = red.to_sql("cars", key="vin")

    assert "jaccard 0.5000" in emitted
    assert "support 2" in emitted
    assert emitted.count("SELECT vin FROM cars WHERE") == 2


def test_engine_options_default_to_an_empty_mapping_not_none():
    assert MiningParameters().engine_options == {}


def test_negative_minimum_support_is_rejected():
    with pytest.raises(ValueError):
        MiningParameters(min_support=-0.1)


def test_negative_redundancy_threshold_is_rejected():
    with pytest.raises(ValueError):
        MiningParameters(redundancy_threshold=-0.1)
