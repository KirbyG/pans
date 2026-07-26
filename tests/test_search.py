import numpy as np
import pytest

from pans.mining import MiningParameters
from pans.predicates import numeric_column
from pans.search import GreedyMiner, best_interval


def test_best_interval_recovers_a_planted_range():
    values = np.arange(100.0)
    target = (values >= 30) & (values < 60)
    found = best_interval(numeric_column("v", values), target)

    assert found.jaccard == 1.0
    assert found.lower == 30.0
    assert found.upper == 59.0


def test_best_interval_finds_a_cut_a_coarse_grid_would_miss():
    # 5000 distinct values and a target boundary that is not on any round
    # fraction: the coarse pass cannot land on it, the refinement must.
    values = np.arange(5000.0)
    target = values >= 1237
    found = best_interval(numeric_column("v", values), target)

    assert found.jaccard == 1.0
    assert found.lower == 1237.0


def test_best_interval_returns_none_for_an_empty_target():
    column = numeric_column("v", np.arange(10.0))
    assert best_interval(column, np.zeros(10, dtype=bool)) is None


def test_best_interval_ignores_missing_values():
    values = np.array([1.0, 2.0, np.nan, 3.0])
    found = best_interval(numeric_column("v", values), np.array([1, 1, 1, 0], dtype=bool))
    assert found.support == 2


def planted(n=400, seed=0):
    """Two columns driven by a hidden group, plus two unrelated ones."""
    rng = np.random.default_rng(seed)
    group = np.zeros(n, dtype=bool)
    group[rng.choice(n, n // 3, replace=False)] = True

    return {
        "driver_a": np.where(group, rng.uniform(10, 20, n), rng.uniform(0, 9, n)),
        "driver_b": np.where(group, rng.uniform(50, 60, n), rng.uniform(70, 99, n)),
        "noise_a": rng.uniform(0, 100, n),
        "noise_b": rng.uniform(0, 100, n),
    }, group


def test_greedy_recovers_a_planted_association():
    columns, group = planted()
    miner = GreedyMiner.from_arrays(columns)
    found = miner.mine(["driver_a", "noise_a"], ["driver_b", "noise_b"], MiningParameters())

    assert found, "expected at least one redescription"
    best = found[0]
    assert best.jaccard > 0.95
    assert (best.left_extent & best.right_extent).sum() == pytest.approx(group.sum(), rel=0.1)


def test_results_are_ordered_by_jaccard():
    columns, _ = planted()
    found = GreedyMiner.from_arrays(columns).mine(list(columns), list(columns), MiningParameters())
    scores = [r.jaccard for r in found]
    assert scores == sorted(scores, reverse=True)


def test_pooling_all_columns_keeps_both_sides_attribute_disjoint():
    """Per-pair disjointness: same pool on both sides, disjointness per result."""
    columns, _ = planted()
    found = GreedyMiner.from_arrays(columns).mine(list(columns), list(columns), MiningParameters())

    assert found
    for red in found:
        assert red.is_attribute_disjoint(), f"{red.left.to_sql()} vs {red.right.to_sql()}"


def test_minimum_support_is_enforced():
    columns, _ = planted()
    miner = GreedyMiner.from_arrays(columns)
    found = miner.mine(list(columns), list(columns), MiningParameters(min_support=0.5))
    for red in found:
        assert red.support >= 0.5 * 400


def test_variable_limits_are_respected():
    columns, _ = planted()
    found = GreedyMiner.from_arrays(columns).mine(
        list(columns),
        list(columns),
        MiningParameters(max_variables_left=1, max_variables_right=1),
    )
    for red in found:
        assert len(red.left.columns()) <= 1
        assert len(red.right.columns()) <= 1


def test_resolved_parameters_include_unsupplied_defaults():
    columns, _ = planted()
    miner = GreedyMiner.from_arrays(columns)
    miner.mine(["driver_a"], ["driver_b"], MiningParameters(min_support=0.02))
    resolved = miner.resolved_parameters()

    # Supplied, and defaults the caller never mentioned.
    assert resolved["min_support"] == "0.02"
    assert resolved["max_variables_left"] == "4"
    assert resolved["coarse_cuts"] == "48"
    assert resolved["refine_points"] == "16"
    assert resolved["engine"] == "pans.search.GreedyMiner"


def test_engine_options_pass_through_into_the_record():
    columns, _ = planted()
    miner = GreedyMiner.from_arrays(columns)
    miner.mine(["driver_a"], ["driver_b"], MiningParameters(engine_options={"custom": "7"}))
    assert miner.resolved_parameters()["custom"] == "7"


def test_duplicate_extents_are_collapsed():
    columns, _ = planted()
    found = GreedyMiner.from_arrays(columns).mine(list(columns), list(columns), MiningParameters())
    keys = {(r.left_extent.tobytes(), r.right_extent.tobytes()) for r in found}
    assert len(keys) == len(found)


def test_tautologies_are_rejected():
    """Two descriptions selecting everything agree perfectly and say nothing.

    Without a floor on uncovered entities the search converges here, since it
    is a fixed point at Jaccard 1.0.
    """
    columns, _ = planted()
    found = GreedyMiner.from_arrays(columns).mine(list(columns), list(columns), MiningParameters())

    n = 400
    for red in found:
        assert red.support <= n - int(0.05 * n)


def test_uncovered_floor_can_be_relaxed_to_admit_broader_findings():
    columns, _ = planted()
    strict = GreedyMiner.from_arrays(columns).mine(
        list(columns), list(columns), MiningParameters(min_uncovered=0.4)
    )
    for red in strict:
        assert red.support <= 400 - int(0.4 * 400)


def test_negative_uncovered_floor_is_rejected():
    with pytest.raises(ValueError):
        MiningParameters(min_uncovered=-0.1)


def test_absolute_support_floor_protects_small_tables():
    """A fraction alone is unsafe when the entity count is small."""
    columns, _ = planted(n=60)
    found = GreedyMiner.from_arrays(columns).mine(
        list(columns), list(columns), MiningParameters(min_support=0.01)
    )
    # 1% of 60 is 0; the floor is what keeps two-entity findings out.
    for red in found:
        assert red.support >= 20


def test_floor_below_one_is_rejected():
    with pytest.raises(ValueError):
        MiningParameters(min_support_floor=0)
