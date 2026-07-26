"""Cross-check the two engines where discretization cannot differ.

On Boolean columns there is nothing to discretize: two distinct values means a
single cut point, so our full-resolution cut points and clired's bucketed ones
are the same set. Any disagreement is therefore a disagreement about the
search or the semantics, not an artefact of how thresholds were chosen.

This is why no compatibility mode is needed. On numeric columns the two engines
cannot agree exactly by construction -- clired searches bucket boundaries while
we search every distinct value -- so agreement there would have to be
approximate and would tell us much less.

Point `PANS_CLIRED` at the executable to run these; without it they skip.
"""

import os
import shutil

import numpy as np
import pytest

from pans.clired_engine import ClíredMiner
from pans.mining import MiningParameters
from pans.search import GreedyMiner


def clired_executable() -> str:
    executable = os.environ.get("PANS_CLIRED") or shutil.which("exec_clired")
    if not executable:
        pytest.skip("set PANS_CLIRED to the clired executable to run these")
    return executable


def boolean_columns(n=400, noise=6, seed=0):
    """One planted association among Boolean columns, plus unrelated ones."""
    rng = np.random.default_rng(seed)
    group = np.zeros(n, dtype=bool)
    group[rng.choice(n, n // 3, replace=False)] = True

    def flip(rate):
        return (group ^ (rng.random(n) < rate)).astype(float)

    columns = {"left_signal": flip(0.03), "right_signal": flip(0.03)}
    for i in range(noise):
        columns[f"left_noise{i}"] = rng.integers(0, 2, n).astype(float)
        columns[f"right_noise{i}"] = rng.integers(0, 2, n).astype(float)
    return columns, group


LEFT = ["left_signal"] + [f"left_noise{i}" for i in range(6)]
RIGHT = ["right_signal"] + [f"right_noise{i}" for i in range(6)]


@pytest.fixture(scope="module")
def both_engines():
    executable = clired_executable()
    columns, group = boolean_columns()
    parameters = MiningParameters(
        min_support=0.05, min_uncovered=0.05, max_variables_left=2, max_variables_right=2
    )

    external = ClíredMiner(columns=columns, executable=executable, timeout=600)
    ours = GreedyMiner.from_arrays(columns)
    return (
        external.mine(LEFT, RIGHT, parameters),
        ours.mine(LEFT, RIGHT, parameters),
        group,
        external,
    )


def test_both_engines_find_the_planted_association(both_engines):
    """Recovered up to complementation, which is the correct expectation.

    Jaccard favours larger sets: a pair and its complements have the same
    symmetric difference, but the complements have a much larger union, so
    they score strictly higher. A planted minority group is therefore better
    described by its complement, and both engines find that rather than the
    group itself.
    """
    theirs, ours, group, _ = both_engines
    assert theirs, "clired found nothing"
    assert ours, "our engine found nothing"

    for label, found in (("clired", theirs), ("ours", ours)):
        best = max(found, key=lambda r: r.jaccard)
        covered = best.left_extent & best.right_extent
        agreement = max((covered == group).mean(), (covered == ~group).mean())
        assert agreement > 0.9, f"{label} recovered a different set ({agreement:.2f})"


def test_the_complement_of_a_minority_group_scores_higher(both_engines):
    """Pins the property the previous test accommodates."""
    _, _, group, _ = both_engines
    noisy = group.copy()
    noisy[:8] = ~noisy[:8]

    def jaccard(a, b):
        return (a & b).sum() / (a | b).sum()

    assert jaccard(~group, ~noisy) > jaccard(group, noisy)


def test_our_best_score_is_at_least_as_good(both_engines):
    """With cut points identical, we should not do worse."""
    theirs, ours, _, _ = both_engines
    assert max(r.jaccard for r in ours) >= max(r.jaccard for r in theirs) - 1e-9


def test_our_best_extent_is_one_clired_also_finds(both_engines):
    """Exact agreement on the finding itself, not merely on the score."""
    theirs, ours, _, _ = both_engines
    their_extents = {(r.left_extent.tobytes(), r.right_extent.tobytes()) for r in theirs}
    best = max(ours, key=lambda r: r.jaccard)
    assert (best.left_extent.tobytes(), best.right_extent.tobytes()) in their_extents


def test_adapter_records_parameters_it_was_never_given(both_engines):
    *_, external = both_engines
    resolved = external.resolved_parameters()

    assert resolved["min_itm_in"] == "0.05"
    assert resolved["max_inits"] == "100", "an unset default is how the teeth run diverged"
    assert resolved["engine"].startswith("clired:")


def test_clired_refuses_overlapping_views():
    """Per-pair disjointness is not reachable through a two-view interface."""
    columns, _ = boolean_columns(n=50, noise=1)
    miner = ClíredMiner(columns=columns, executable="unused")
    with pytest.raises(ValueError, match="disjoint views"):
        miner.mine(["left_signal"], ["left_signal"], MiningParameters())
