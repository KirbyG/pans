"""The inner surface: what crosses the boundary between us and a search engine.

Descriptions are structured predicates over *named* columns. An interface
speaking a particular engine's query dialect is that engine's interface under
another name, and substituting the engine then means rewriting everything above
it. See `docs/architecture.md`.
"""

import importlib.metadata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np


def pans_version() -> str:
    """Which release of this library resolved the parameters and ran the search.

    `docs/architecture.md` asks a run record for engine identity *and* version,
    because "output schemas drift between releases". The identity alone is not
    enough here either: `pans.search.GreedyMiner` named a different search in
    0.2.0 than in 0.2.7 — what gets loaded, which intervals are admitted and how
    identifiers are quoted all changed underneath the name. Two runs with equal
    `resolved_parameters` and different versions are not comparable, and without
    this field nothing says so.

    Returns "unknown" rather than raising. A source checkout with nothing
    installed still mines; refusing to run because the metadata is absent would
    trade a complete record for no record at all.
    """
    try:
        return importlib.metadata.version("spile-pans")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


@dataclass(frozen=True)
class Literal:
    """`lower <= column <= upper`, either bound optional.

    Bounds are values occurring in the column, so the rendered SQL reproduces
    exactly against the source table.
    """

    column: str
    lower: float | None = None
    upper: float | None = None

    def columns(self) -> frozenset[str]:
        return frozenset({self.column})

    def mask(self, view: Mapping[str, np.ndarray]) -> np.ndarray:
        values = view[self.column]
        result = np.ones(len(values), dtype=bool)
        if self.lower is not None:
            result &= values >= self.lower
        if self.upper is not None:
            result &= values <= self.upper
        return result & ~np.isnan(values)

    def to_sql(self) -> str:
        """The literal as a WHERE clause, with the column name quoted.

        Bare identifiers are fine until a customer's column is named after a
        keyword. The periodic table has one called `Group`, and BigQuery reads
        it as the start of GROUP BY — so the finding was rendered into an email
        as SQL the reader was told they could run, and could not, and the same
        clause interpolated into the plot query failed there too.

        Backticks are BigQuery's quoting rather than anyone's, which makes this
        the wrong place for it: a description is supposed to be engine-agnostic
        and the dialect belongs in the warehouse adapter. This is the cheap
        half of that fix. See #18.
        """
        name = f"`{self.column}`"
        parts = []
        if self.lower is not None:
            parts.append(f"{name} >= {float(self.lower)!r}")
        if self.upper is not None:
            parts.append(f"{name} <= {float(self.upper)!r}")
        return " AND ".join(parts) if parts else f"{name} IS NOT NULL"


@dataclass(frozen=True)
class Junction:
    """`AND` or `OR` over two or more sub-descriptions."""

    op: str
    parts: tuple

    def __post_init__(self):
        if self.op not in ("AND", "OR"):
            raise ValueError(f"op must be AND or OR, got {self.op!r}")
        if len(self.parts) < 2:
            raise ValueError("a junction needs at least two parts")

    def columns(self) -> frozenset[str]:
        return frozenset().union(*(part.columns() for part in self.parts))

    def mask(self, view: Mapping[str, np.ndarray]) -> np.ndarray:
        combine = np.logical_and if self.op == "AND" else np.logical_or
        masks = [part.mask(view) for part in self.parts]
        result = masks[0]
        for other in masks[1:]:
            result = combine(result, other)
        return result

    def to_sql(self) -> str:
        rendered = [
            f"({part.to_sql()})" if isinstance(part, Junction) else part.to_sql()
            for part in self.parts
        ]
        return f" {self.op} ".join(rendered)


Description = Literal | Junction


@dataclass(frozen=True)
class Redescription:
    """Two descriptions covering nearly the same entities.

    Extents are carried rather than recomputed: they are what the engine
    actually found, and re-deriving them would hide a disagreement between the
    engine's semantics and ours instead of surfacing it.
    """

    left: Description
    right: Description
    left_extent: np.ndarray
    right_extent: np.ndarray

    @property
    def contingency(self) -> tuple[int, int, int, int]:
        """`(left only, right only, both, neither)`."""
        left, right = self.left_extent, self.right_extent
        both = int((left & right).sum())
        return (
            int((left & ~right).sum()),
            int((right & ~left).sum()),
            both,
            int((~left & ~right).sum()),
        )

    @property
    def support(self) -> int:
        """Entities covered by both descriptions."""
        return int((self.left_extent & self.right_extent).sum())

    @property
    def jaccard(self) -> float:
        union = int((self.left_extent | self.right_extent).sum())
        return self.support / union if union else 0.0

    def is_attribute_disjoint(self) -> bool:
        """Whether the two sides share no column.

        The condition that keeps a pair from being a restatement, and the one
        that replaces a fixed view partition.
        """
        return not (self.left.columns() & self.right.columns())

    def to_sql(self, table: str, key: str = "id") -> str:
        left_only, right_only, both, _ = self.contingency
        return "\n".join(
            [
                f"-- jaccard {self.jaccard:.4f} | support {self.support}"
                f" | contingency {left_only}/{right_only}/{both}",
                f"SELECT {key} FROM {table} WHERE {self.left.to_sql()};",
                f"SELECT {key} FROM {table} WHERE {self.right.to_sql()};",
            ]
        )


@dataclass(frozen=True)
class MiningParameters:
    """Search constraints meaningful to any engine.

    Engine internals -- bucketing widths, candidate queue sizes -- are not
    generalizable and belong in `engine_options`, passed through opaquely and
    recorded. A job's record must hold what the engine *resolved*, including
    defaults never supplied, since an unrecorded default can change results by
    a large factor without appearing anywhere in the configuration.
    """

    min_support: float = 0.01
    min_support_floor: int = 20
    """Absolute floor on entities covered, applied alongside `min_support`.

    A fraction alone is unsafe on small tables. 1% of 28,886 entities is 288
    and reasonable; 1% of 217 is 2, and a pair of entities can always be
    picked out by some narrow interval on each side, so every finding scores
    perfectly and means nothing. Support is also the control that stops a
    finding being an identifier for the handful of entities in it, and that
    concern does not scale with table size either.
    """
    min_uncovered: float = 0.05
    """Fraction of entities a redescription must leave out.

    Without a floor here the search converges on tautologies: two descriptions
    that each select everything agree perfectly and say nothing.
    """
    redundancy_threshold: float = 0.9
    """Extent Jaccard at which findings are reported as saying the same rows."""
    max_variables_left: int = 4
    max_variables_right: int = 4
    allow_negation: bool = False
    forbidden_pairs: frozenset = frozenset()
    """Column pairs barred from appearing on opposite sides, as frozensets.

    Strictly more expressive than a view partition, which bars every pair
    within a side and so forces transitivity: a column redundant with one
    group must be assigned to it wholesale, losing its pairings with the
    other. A column carrying signal between two instruments has no
    non-destructive assignment, and those are the columns findings rest on.
    """
    ban_fraction: float = 0.0
    """Share of the leading column pairs barred each round, 0 to disable.

    Barring one pair per stability window cannot reach the ban counts needed to
    change what the search covers: there are thousands of pairs and each ban
    costs a full window. Barring the leading share in a batch converges in
    rounds rather than in windows.
    """
    stop_below_jaccard: float = 0.0
    """Stop once a round's best finding falls below this, 0 to disable.

    The termination condition worth having: keep barring and re-seeding until
    what remains is not worth reporting, rather than until a step budget runs
    out.
    """
    explore_rounds: int = 1
    """Sweeps over the seed pairs, so later growth benefits from earlier bans.

    A single sweep bans as it goes, which means a pair barred partway through
    only affects the seeds after it; everything already grown was grown without
    it. Re-seeding under the accumulated bans is what lets the constraint reach
    the whole space. Sweeping stops early once a round adds no new bans.
    """
    explore_patience: int = 0
    """Steps a column pair may stay dominant before it is barred, 0 to disable.

    Credit accumulates per column pair: after each redescription, every pair of
    an atom's column on the left with one on the right gains that
    redescription's Jaccard, so a pair earns in proportion to how often and how
    strongly it appears. When one pair holds the lead for this many consecutive
    steps it is barred and the search continues without it.

    This never decides whether a pair is redundant or informative, which is the
    judgement correlation could not make. It only refuses to let any one pair
    keep winning.
    """
    engine_options: Mapping[str, str] = None

    def __post_init__(self):
        if self.min_support < 0:
            raise ValueError("min_support cannot be negative")
        if self.min_uncovered < 0:
            raise ValueError("min_uncovered cannot be negative")
        if self.redundancy_threshold < 0:
            raise ValueError("redundancy_threshold cannot be negative")
        if self.min_support_floor < 1:
            raise ValueError("min_support_floor must be at least 1")
        object.__setattr__(self, "engine_options", dict(self.engine_options or {}))
        object.__setattr__(
            self, "forbidden_pairs", frozenset(frozenset(p) for p in self.forbidden_pairs)
        )

    def support_bounds(self, size: int) -> tuple[int, int]:
        """Entities a finding must cover, at least and at most, over `size` rows.

        `min_support` and `min_uncovered` are fractions below 1 and counts at or
        above it, so neither means anything in entities until the table's height
        is known. Resolving them here rather than inside the search is what lets
        a spec be checked against a table without reading its values.
        """
        fraction = int(self.min_support * size) if self.min_support < 1 else int(self.min_support)
        uncovered = (
            int(self.min_uncovered * size) if self.min_uncovered < 1 else int(self.min_uncovered)
        )
        return max(fraction, self.min_support_floor), size - uncovered


class Miner(Protocol):
    """Whatever performs the search.

    An external binary sits behind this as a subprocess; an in-process engine
    sits behind it directly. Nothing above the boundary knows which.
    """

    def mine(
        self,
        left: Sequence[str],
        right: Sequence[str],
        parameters: MiningParameters,
    ) -> Sequence[Redescription]:
        """Mine with left descriptions drawn from `left`, right from `right`.

        A miner holds its prepared columns, so the same preparation serves
        several view assignments -- which is what an ensemble over partitions
        needs. Passing the same names for both sides expresses per-pair
        attribute disjointness: every column is available to either side, and
        disjointness is enforced per redescription.
        """
        ...

    def resolved_parameters(self) -> Mapping[str, str]:
        """Every parameter the last run actually used, defaults included."""
        ...
