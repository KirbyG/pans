import numpy as np
import pytest

from pans.predicates import categorical_column, numeric_column


def test_cuts_count_distinct_values_not_rows():
    col = numeric_column("v", np.array([5.0, 1.0, 5.0, 3.0, 1.0]))
    assert col.cuts == 3
    assert list(col.values) == [1.0, 3.0, 5.0]


def test_full_range_selects_every_present_row():
    col = numeric_column("v", np.array([5.0, 1.0, 3.0]))
    assert col.extent(0, col.cuts).all()


def test_empty_range_selects_nothing():
    col = numeric_column("v", np.array([5.0, 1.0, 3.0]))
    assert not col.extent(1, 1).any()


def test_extent_selects_the_rows_in_the_value_range():
    col = numeric_column("v", np.array([5.0, 1.0, 3.0, 4.0]))
    # values are [1, 3, 4, 5]; cuts 1..3 means 3 <= v <= 4.
    assert list(col.extent(1, 3)) == [False, False, True, True]


def test_tied_values_cannot_be_split():
    # Four rows, two distinct values. A cut cannot separate the two 1.0s.
    col = numeric_column("v", np.array([1.0, 2.0, 1.0, 2.0]))
    assert col.cuts == 2
    assert list(col.extent(0, 1)) == [True, False, True, False]


def test_prefix_extents_are_nested():
    col = numeric_column("v", np.array([4.0, 1.0, 3.0, 2.0]))
    previous = col.extent(0, 0)
    for hi in range(1, col.cuts + 1):
        current = col.extent(0, hi)
        assert (previous <= current).all(), "prefixes must grow monotonically"
        previous = current


def test_support_matches_the_materialized_mask():
    rng = np.random.default_rng(0)
    col = numeric_column("v", rng.integers(0, 10, 200).astype(float))
    for lo in range(col.cuts + 1):
        for hi in range(lo, col.cuts + 1):
            assert col.support(lo, hi) == int(col.extent(lo, hi).sum())


def test_missing_values_are_excluded_from_every_interval():
    col = numeric_column("v", np.array([1.0, np.nan, 3.0]))
    assert col.cuts == 2
    assert list(col.missing) == [False, True, False]
    assert list(col.extent(0, col.cuts)) == [True, False, True]


def test_out_of_range_cuts_are_rejected():
    col = numeric_column("v", np.array([1.0, 2.0]))
    with pytest.raises(IndexError):
        col.extent(0, 3)
    with pytest.raises(IndexError):
        col.extent(2, 1)


def test_sql_uses_real_values_and_drops_bounds_at_the_extremes():
    col = numeric_column("bio1", np.array([1.0, 2.5, 4.0]))
    assert col.to_sql(1, 2) == "bio1 >= 2.5 AND bio1 <= 2.5"
    assert col.to_sql(0, 2) == "bio1 <= 2.5"
    assert col.to_sql(1, 3) == "bio1 >= 2.5"
    assert col.to_sql(0, 3) == "bio1 IS NOT NULL"
    assert col.to_sql(1, 1) == "FALSE"


def test_categorical_levels_become_masks():
    col = categorical_column("folds", np.array(["EU", "AF", "EU"]))
    assert col.levels == ["AF", "EU"]
    assert list(col.extent(1)) == [True, False, True]
    assert col.to_sql(0) == "folds = 'AF'"


def test_categorical_masks_partition_the_rows():
    rng = np.random.default_rng(1)
    labels = rng.choice(["a", "b", "c"], 100)
    col = categorical_column("k", labels)
    assert col.masks.sum(axis=0).max() == 1, "levels must be mutually exclusive"
    assert col.masks.any(axis=0).all(), "every row belongs to some level"
