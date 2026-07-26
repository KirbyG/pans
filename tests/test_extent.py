import numpy as np

from pans.extent import jaccard, support


def mask(*bits: int) -> np.ndarray:
    return np.array(bits, dtype=bool)


def test_support_counts_selected_rows():
    assert support(mask(1, 0, 1, 1)) == 3
    assert support(mask(0, 0, 0)) == 0


def test_jaccard_of_identical_extents_is_one():
    extent = mask(1, 0, 1, 1, 0)
    assert jaccard(extent, extent) == 1.0


def test_jaccard_of_disjoint_extents_is_zero():
    assert jaccard(mask(1, 1, 0, 0), mask(0, 0, 1, 1)) == 0.0


def test_jaccard_counts_intersection_over_union():
    # 2 shared, 4 in the union.
    assert jaccard(mask(1, 1, 1, 0), mask(0, 1, 1, 1)) == 0.5


def test_jaccard_of_two_empty_extents_is_zero_not_nan():
    assert jaccard(mask(0, 0, 0), mask(0, 0, 0)) == 0.0


def test_jaccard_is_symmetric():
    left, right = mask(1, 1, 0, 1, 0), mask(0, 1, 1, 1, 0)
    assert jaccard(left, right) == jaccard(right, left)
