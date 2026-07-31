"""Greedy redescription search over interval predicates.

The shape is ReReMi's: score initial variable pairs, then repeatedly extend
whichever side improves most, until nothing does. What differs is how intervals
are chosen. Rather than bucketing a numeric column into a fixed number of
segments and searching only bucket boundaries, cut points here are the column's
actual distinct values, with a coarse scan locating the region and a full
resolution pass refining it.

Sides are constrained by attribute disjointness per redescription rather than by
a fixed view partition, so a column is available to one side exactly while the
other is not using it.
"""

import collections
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from pans.mining import (
    Description,
    Junction,
    Literal,
    MiningParameters,
    Redescription,
    pans_version,
)
from pans.predicates import NumericColumn, numeric_column

# Candidate cut points examined in the coarse pass. The refinement pass then
# searches at full resolution around the winner, so this bounds work per step
# without bounding which thresholds are reachable.
COARSE_CUTS = 48
REFINE_POINTS = 16
REFINE_SHRINK = 8

# Fractions at which a column is split to seed the alternating search. Seeding
# from the whole column is a fixed point -- everything matches everything -- so
# seeds must be proper subsets.
SEED_SPLITS = (0.25, 0.5, 0.75)


@dataclass(frozen=True)
class Interval:
    """A scored interval on one column."""

    column: str
    lower: float | None
    upper: float | None
    jaccard: float
    support: int

    def to_literal(self) -> Literal:
        return Literal(self.column, self.lower, self.upper)


def _cut_grid(count: int, limit: int) -> np.ndarray:
    """Evenly spaced cut indices, or all of them when there are few."""
    if count + 1 <= limit:
        return np.arange(count + 1)
    return np.unique(np.linspace(0, count, limit).astype(np.int64))


def _around(centre: int, radius: int, count: int) -> np.ndarray:
    """At most REFINE_POINTS cut indices spanning `centre` +/- `radius`."""
    low = max(0, centre - radius)
    high = min(count, centre + radius)
    if high - low + 1 <= REFINE_POINTS:
        return np.arange(low, high + 1)
    return np.unique(np.linspace(low, high, REFINE_POINTS).astype(np.int64))


def _scan(column: NumericColumn, cumulative: np.ndarray, target_size: int, cuts: np.ndarray):
    """Best (lo, hi) over the given cut indices, by Jaccard against the target.

    Uses cumulative target membership along the column's sort order, so each
    candidate interval costs O(1) regardless of how many entities it covers.
    """
    lo, hi = np.triu_indices(len(cuts), 1)
    lo_cut, hi_cut = cuts[lo], cuts[hi]

    positions = column.boundaries
    intersection = cumulative[positions[hi_cut]] - cumulative[positions[lo_cut]]
    size = positions[hi_cut] - positions[lo_cut]
    union = size + target_size - intersection

    scores = np.where(union > 0, intersection / np.maximum(union, 1), 0.0)

    # The span from the first cut to the last has no bound on either side, so it
    # selects every non-null row: a no-op under AND and a tautology under OR. It
    # can still score well -- against a target covering most of the table it
    # scores very well -- and then it occupies a variable slot while saying
    # nothing. Scoring it below zero drops it without dropping the column: the
    # scan goes on to return the best *proper* interval instead.
    scores = np.where((lo_cut == 0) & (hi_cut == column.cuts), -1.0, scores)

    best = int(np.argmax(scores))
    return int(lo_cut[best]), int(hi_cut[best]), float(scores[best]), int(intersection[best])


def best_interval(column: NumericColumn, target: np.ndarray) -> Interval | None:
    """Interval on `column` whose extent best matches `target` by Jaccard."""
    target_size = int(target.sum())
    if target_size == 0 or column.cuts == 0:
        return None

    cumulative = np.concatenate([[0], np.cumsum(target[column.order])]).astype(np.int64)

    coarse = _cut_grid(column.cuts, COARSE_CUTS)
    lo, hi, score, _ = _scan(column, cumulative, target_size, coarse)
    if score < 0:
        # Every candidate was the whole column, which happens when there is only
        # one cut to place. The column has no interval that says anything.
        return None

    # Descend around each boundary independently, shrinking the radius until it
    # reaches individual cut points. Refining the whole span at once would build
    # a candidate set quadratic in the column's distinct values -- 40 million
    # pairs on a column with 9,000 of them -- while this stays bounded per round
    # and still lands on an exact cut.
    radius = max(1, column.cuts // max(len(coarse) - 1, 1))
    while True:
        candidates = np.unique(
            np.concatenate(
                [
                    _around(lo, radius, column.cuts),
                    _around(hi, radius, column.cuts),
                ]
            )
        )
        if len(candidates) > 1:
            lo, hi, score, _ = _scan(column, cumulative, target_size, candidates)
        if radius <= 1:
            break
        radius = max(1, radius // REFINE_SHRINK)

    support = int(column.boundaries[hi] - column.boundaries[lo])
    if support == 0:
        return None
    if score < 0 or (lo == 0 and hi == column.cuts):
        # Refinement re-scans, so the whole-column span has to be refused here
        # as well as in the coarse pass. The second half of this condition is
        # belt and braces: it is what `IS NOT NULL` would be rendered from, and
        # it is cheaper to check than to recognise later in a customer's email.
        return None
    return Interval(
        column=column.name,
        lower=None if lo == 0 else float(column.values[lo]),
        upper=None if hi == column.cuts else float(column.values[hi - 1]),
        jaccard=score,
        support=support,
    )


def _combine(description: Description, literal: Literal, op: str) -> Description:
    if isinstance(description, Junction) and description.op == op:
        return Junction(op, description.parts + (literal,))
    return Junction(op, (description, literal))


@dataclass
class GreedyMiner:
    """Greedy redescription search. Implements the `Miner` protocol."""

    columns: Mapping[str, NumericColumn]
    _resolved: dict = None
    _banned: set = field(default_factory=set)
    rounds: list = field(default_factory=list)

    @classmethod
    def from_arrays(cls, columns: Mapping[str, np.ndarray]) -> "GreedyMiner":
        return cls(columns={name: numeric_column(name, values) for name, values in columns.items()})

    def resolved_parameters(self) -> Mapping[str, str]:
        """Everything the last run used, defaults included."""
        return dict(self._resolved or {})

    def mine(
        self,
        left: Sequence[str],
        right: Sequence[str],
        parameters: MiningParameters,
    ) -> list[Redescription]:
        """Mine redescriptions drawing left descriptions from `left`, right from `right`.

        Passing the same column names for both sides is how per-pair attribute
        disjointness is expressed: every column is a candidate for either side,
        and disjointness is enforced per redescription rather than globally.
        """
        size = next(iter(self.columns.values())).size
        floor, ceiling = parameters.support_bounds(size)
        self._resolved = {
            "min_support": str(parameters.min_support),
            "min_support_entities": str(floor),
            "min_support_floor": str(parameters.min_support_floor),
            "min_uncovered": str(parameters.min_uncovered),
            "redundancy_threshold": str(parameters.redundancy_threshold),
            "max_support_entities": str(ceiling),
            "max_variables_left": str(parameters.max_variables_left),
            "max_variables_right": str(parameters.max_variables_right),
            "allow_negation": str(parameters.allow_negation),
            "forbidden_pairs": str(len(parameters.forbidden_pairs)),
            "explore_patience": str(parameters.explore_patience),
            "explore_rounds": str(parameters.explore_rounds),
            "ban_fraction": str(parameters.ban_fraction),
            "stop_below_jaccard": str(parameters.stop_below_jaccard),
            "coarse_cuts": str(COARSE_CUTS),
            "refine_points": str(REFINE_POINTS),
            "refine_shrink": str(REFINE_SHRINK),
            "engine": "pans.search.GreedyMiner",
            "pans_version": pans_version(),
            **dict(parameters.engine_options),
        }

        self._banned = set()
        credit = collections.defaultdict(float)
        state = {"leader": None, "streak": 0}

        found = []
        self.rounds = []
        for _ in range(max(1, parameters.explore_rounds)):
            before = len(self._banned)
            batch = self._sweep(left, right, parameters, floor, ceiling, credit, state)
            found.extend(batch)
            best = max((r.jaccard for r in batch), default=0.0)

            if parameters.ban_fraction and credit:
                ranked = sorted(credit, key=credit.get, reverse=True)
                cut = max(1, int(len(ranked) * parameters.ban_fraction))
                for pair in ranked[:cut]:
                    self._banned.add(pair)
                    del credit[pair]

            self.rounds.append({"findings": len(batch), "best": best, "banned": len(self._banned)})
            if parameters.stop_below_jaccard and best < parameters.stop_below_jaccard:
                break
            if not batch or len(self._banned) == before:
                break

        return self._deduplicate(found)

    def _sweep(self, left, right, parameters, floor, ceiling, credit, state):
        """One pass over every ordered column pair, banning as it goes."""
        found = []
        for left_name in left:
            for right_name in right:
                if left_name == right_name:
                    continue
                pair = frozenset((left_name, right_name))
                if pair in parameters.forbidden_pairs or pair in self._banned:
                    continue
                seeded = self._seed(left_name, right_name, floor, ceiling)
                if seeded is None:
                    continue
                grown = self._grow(seeded, left, right, parameters, floor, ceiling)
                found.append(grown)

                if parameters.explore_patience or parameters.ban_fraction:
                    for one in grown.left.columns():
                        for other in grown.right.columns():
                            if one != other:
                                credit[frozenset((one, other))] += grown.jaccard
                    if not parameters.explore_patience:
                        continue
                    best = max(credit, key=credit.get)
                    if best == state["leader"]:
                        state["streak"] += 1
                        if state["streak"] >= parameters.explore_patience:
                            self._banned.add(best)
                            del credit[best]
                            state["leader"], state["streak"] = None, 0
                    else:
                        state["leader"], state["streak"] = best, 1

        return found

    def _seed(
        self, left_name: str, right_name: str, floor: int, ceiling: int
    ) -> Redescription | None:
        """Best single-literal pair on two columns.

        Alternating optimisation from several proper-subset starting points.
        A single start at the whole column would not move: the full extent
        matches the full extent, and the search would return a tautology.
        """
        left_column = self.columns[left_name]
        right_column = self.columns[right_name]
        view = self._view()

        starts = []
        for fraction in SEED_SPLITS:
            cut = max(1, min(right_column.cuts - 1, int(right_column.cuts * fraction)))
            starts.append(right_column.extent(0, cut))
            starts.append(right_column.extent(cut, right_column.cuts))

        best = None
        for start in starts:
            target = start
            candidate = None
            for _ in range(3):
                left_side = best_interval(left_column, target)
                if left_side is None:
                    break
                left_extent = left_side.to_literal().mask(view)
                right_side = best_interval(right_column, left_extent)
                if right_side is None:
                    break
                right_extent = right_side.to_literal().mask(view)
                candidate = Redescription(
                    left_side.to_literal(), right_side.to_literal(), left_extent, right_extent
                )
                target = right_extent
            if candidate is None or not self._admissible(candidate, floor, ceiling):
                continue
            if best is None or candidate.jaccard > best.jaccard:
                best = candidate
        return best

    @staticmethod
    def _admissible(red: Redescription, floor: int, ceiling: int) -> bool:
        """Enough entities covered, and enough left out."""
        return floor <= red.support <= ceiling

    def _view(self) -> Mapping[str, np.ndarray]:
        return _ColumnView(self.columns)

    def _grow(
        self,
        current: Redescription,
        left: Sequence[str],
        right: Sequence[str],
        parameters: MiningParameters,
        floor: int,
        ceiling: int,
    ) -> Redescription:
        view = self._view()
        while True:
            best, best_score = None, current.jaccard
            left_used = current.left.columns()
            right_used = current.right.columns()

            candidates = []
            if len(left_used) < parameters.max_variables_left:
                candidates += [(name, "left") for name in left if name not in right_used]
            if len(right_used) < parameters.max_variables_right:
                candidates += [(name, "right") for name in right if name not in left_used]

            for name, side in candidates:
                used = left_used if side == "left" else right_used
                opposite = right_used if side == "left" else left_used
                if name in used:
                    continue
                if any(
                    frozenset((name, other)) in parameters.forbidden_pairs for other in opposite
                ):
                    continue
                if any(frozenset((name, other)) in self._banned for other in opposite):
                    continue
                target = current.right_extent if side == "left" else current.left_extent
                interval = best_interval(self.columns[name], target)
                if interval is None:
                    continue
                for op in ("AND", "OR"):
                    candidate = self._apply(current, interval, side, op, view)
                    if (
                        self._admissible(candidate, floor, ceiling)
                        and candidate.jaccard > best_score
                    ):
                        best, best_score = candidate, candidate.jaccard

            if best is None:
                return current
            current = best

    def _apply(self, current, interval, side, op, view) -> Redescription:
        literal = interval.to_literal()
        if side == "left":
            description = _combine(current.left, literal, op)
            return Redescription(
                description, current.right, description.mask(view), current.right_extent
            )
        description = _combine(current.right, literal, op)
        return Redescription(current.left, description, current.left_extent, description.mask(view))

    @staticmethod
    def _deduplicate(found: Sequence[Redescription]) -> list[Redescription]:
        """One redescription per distinct pair of extents, best first."""
        seen, unique = set(), []
        for red in sorted(found, key=lambda r: -r.jaccard):
            key = (red.left_extent.tobytes(), red.right_extent.tobytes())
            if key not in seen:
                seen.add(key)
                unique.append(red)
        return unique


class _ColumnView(Mapping):
    """Column values by name, without materializing a second copy."""

    def __init__(self, columns: Mapping[str, NumericColumn]):
        self._columns = columns
        self._cache: dict[str, np.ndarray] = {}

    def __getitem__(self, name: str) -> np.ndarray:
        if name not in self._cache:
            column = self._columns[name]
            values = np.full(column.size, np.nan)
            values[column.order] = np.repeat(column.values, np.diff(column.boundaries))
            self._cache[name] = values
        return self._cache[name]

    def __iter__(self):
        return iter(self._columns)

    def __len__(self):
        return len(self._columns)
