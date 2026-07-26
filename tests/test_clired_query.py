import numpy as np
import pytest

from pans.clired_query import Bound, Junction, evaluate, parse


def cols(*arrays):
    return [np.array(a, dtype=float) for a in arrays]


def test_one_sided_bounds_parse_from_either_direction():
    assert parse("v2<0.5") == Bound(2, None, 0.5)
    assert parse("0.5<v2") == Bound(2, 0.5, None)


def test_two_sided_bound_is_one_literal_not_a_conjunction():
    assert parse("0.1<v7<0.9") == Bound(7, 0.1, 0.9)


def test_negative_bounds_parse():
    assert parse("-39.867<v10") == Bound(10, -39.867, None)


def test_conjunction_binds_tighter_than_disjunction():
    tree = parse("v0<1 & v1<1 | v2<1")
    assert isinstance(tree, Junction) and tree.op == "|"
    assert tree.parts[0].op == "&"


def test_parentheses_override_precedence():
    tree = parse("v0<1 & ( v1<1 | v2<1 )")
    assert isinstance(tree, Junction) and tree.op == "&"


def test_nested_parentheses_round_trip():
    tree = parse("( ( 0.846<v0 & v1<0.4 ) | 0.033<v2<0.138 ) & v3<0.348")
    assert isinstance(tree, Junction) and tree.op == "&"


def test_bounds_are_inclusive_at_both_ends():
    # The reading that reproduces published results; see Bound's docstring.
    columns = cols([0.0, 0.5, 1.0])
    assert list(evaluate("0.5<v0", columns)) == [False, True, True]
    assert list(evaluate("v0<0.5", columns)) == [True, True, False]
    assert list(evaluate("0.5<v0<0.5", columns)) == [False, True, False]


def test_conjunction_and_disjunction_evaluate():
    columns = cols([0.0, 1.0, 2.0], [2.0, 1.0, 0.0])
    assert list(evaluate("1.0<v0 & 1.0<v1", columns)) == [False, True, False]
    assert list(evaluate("2.0<v0 | 2.0<v1", columns)) == [True, False, True]


def test_missing_values_never_satisfy_a_bound():
    columns = cols([1.0, np.nan, 3.0])
    assert list(evaluate("v0<10", columns)) == [True, False, True]
    assert list(evaluate("0.0<v0", columns)) == [True, False, True]


def test_bare_variable_is_a_boolean_asserted_true():
    # Boolean columns are carried as 0/1, so truth is `>= 1`.
    assert parse("v3") == Bound(3, 1.0, None)
    columns = cols([0.0, 1.0, 0.0, 1.0])
    assert list(evaluate("v0", columns)) == [False, True, False, True]


def test_bare_variables_combine_like_any_other_literal():
    columns = cols([0.0, 1.0, 1.0], [1.0, 1.0, 0.0])
    assert list(evaluate("v0 & v1", columns)) == [False, True, False]
    assert list(evaluate("v0 | v1", columns)) == [True, True, True]


def test_mixed_bare_and_bounded_literals_parse():
    columns = cols([0.0, 1.0, 1.0], [5.0, 5.0, 9.0])
    assert list(evaluate("v0 & v1<6", columns)) == [False, True, False]


def test_malformed_queries_are_rejected():
    for text in ["", "v0 < ", "( v0<1", "v0<1 )", "1<2", "v0<1 &"]:
        with pytest.raises(ValueError):
            parse(text)
