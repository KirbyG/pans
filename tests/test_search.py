import numpy as np
import pytest

from pans.mining import MiningParameters, pans_version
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
    assert resolved["redundancy_threshold"] == "0.9"
    assert resolved["coarse_cuts"] == "48"
    assert resolved["refine_points"] == "16"
    assert resolved["engine"] == "pans.search.GreedyMiner"


def test_the_record_names_the_version_that_produced_it():
    """The class name is stable across releases that changed the search.

    `pans.search.GreedyMiner` meant a different search in 0.2.0 than in 0.2.7,
    so a record carrying only the identity cannot tell two incomparable runs
    apart. Asserting the field is present and non-empty rather than asserting a
    number, because the number is whatever is installed.
    """
    columns, _ = planted()
    miner = GreedyMiner.from_arrays(columns)
    miner.mine(["driver_a"], ["driver_b"], MiningParameters())

    assert miner.resolved_parameters()["pans_version"] == pans_version()
    assert miner.resolved_parameters()["pans_version"]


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


def gappy(n=400, seed=3):
    """Planted structure, with missing values.

    Gaps are what let an unbounded literal survive the uncovered floor. A bare
    `IS NOT NULL` over a complete column selects everything and is refused for
    leaving nothing out; over a column with holes it selects only the rows that
    have a value, which can sit just inside the floor while still saying
    nothing about them.
    """
    rng = np.random.default_rng(seed)
    group = np.zeros(n, dtype=bool)
    group[rng.choice(n, n // 3, replace=False)] = True

    columns = {
        "driver_a": np.where(group, rng.uniform(10, 20, n), rng.uniform(0, 9, n)),
        "driver_b": np.where(group, rng.uniform(50, 60, n), rng.uniform(70, 99, n)),
        "holey_a": rng.uniform(0, 100, n),
        "holey_b": rng.uniform(0, 100, n),
    }
    for name in ("holey_a", "holey_b"):
        column = columns[name]
        column[rng.choice(n, n // 12, replace=False)] = np.nan
    return columns, group


def test_best_interval_never_returns_a_literal_with_neither_bound():
    """A target of every row used to be matched perfectly by the whole column.

    That interval renders as `IS NOT NULL`: a no-op under AND and a tautology
    under OR. The scan must fall back to the best proper interval rather than
    take the perfect score.
    """
    column = numeric_column("v", np.arange(100.0))
    found = best_interval(column, np.ones(100, dtype=bool))

    assert found is not None
    assert not (found.lower is None and found.upper is None), found
    assert found.jaccard < 1.0, "a bounded interval cannot match every row exactly"


def test_a_column_of_one_value_offers_no_interval_at_all():
    """The only span available is the whole column, so there is nothing to say."""
    column = numeric_column("c", np.full(20, 7.0))
    assert best_interval(column, np.ones(20, dtype=bool)) is None


def test_a_one_sided_interval_is_still_allowed():
    """Only *neither* bound is a tautology. One bound is a real restriction."""
    values = np.arange(50.0)
    found = best_interval(numeric_column("v", values), values >= 20)

    assert found.lower == 20.0
    assert found.upper is None


def test_no_mined_description_contains_an_unbounded_atom():
    columns, _ = gappy()
    found = GreedyMiner.from_arrays(columns).mine(
        list(columns), list(columns), MiningParameters()
    )

    assert found, "expected the planted association to still be found"
    for red in found:
        for sql in (red.left.to_sql(), red.right.to_sql()):
            assert "IS NOT NULL" not in sql, sql
