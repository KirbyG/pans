"""Atomic predicates as slices of a sort permutation.

See `docs/atomic-predicates.md`. The short version: sorting entities by a
numeric column makes every threshold extent a prefix of one permutation, so an
interval predicate is a contiguous slice and the whole predicate space for a
column is addressable by two integers.

Cut points are indexed by *distinct value*, not by row position. A slice landing
inside a group of equal values would not correspond to any `a <= v <= b`, so
those positions must not be addressable in the first place.
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class NumericColumn:
    """One numeric column, prepared for interval predicates.

    `order` lists entity indices sorted by value, missing entities excluded.
    `boundaries[i]` is where the i-th distinct value begins in `order`, so the
    extent of values[i:j] is `order[boundaries[i]:boundaries[j]]`.
    """

    name: str
    size: int
    values: np.ndarray
    order: np.ndarray
    boundaries: np.ndarray
    missing: np.ndarray

    @property
    def cuts(self) -> int:
        """Number of distinct values, and so of addressable cut points."""
        return len(self.values)

    def extent(self, lo: int, hi: int) -> np.ndarray:
        """Mask for `values[lo] <= column <= values[hi - 1]`.

        `lo == hi` is the empty extent. Entities with a missing value are
        excluded from every interval, matching SQL, where a comparison against
        NULL is unknown rather than true.
        """
        if not 0 <= lo <= hi <= self.cuts:
            raise IndexError(f"cut range ({lo}, {hi}) outside 0..{self.cuts}")
        mask = np.zeros(self.size, dtype=bool)
        mask[self.order[self.boundaries[lo] : self.boundaries[hi]]] = True
        return mask

    def support(self, lo: int, hi: int) -> int:
        """Rows selected, without materializing the mask."""
        if not 0 <= lo <= hi <= self.cuts:
            raise IndexError(f"cut range ({lo}, {hi}) outside 0..{self.cuts}")
        return int(self.boundaries[hi] - self.boundaries[lo])

    def to_sql(self, lo: int, hi: int) -> str:
        """Render the interval as a SQL condition.

        Bounds are actual values from the column, never interpolated midpoints,
        so the emitted SQL reproduces exactly against the source table.
        """
        if lo == hi:
            return "FALSE"
        # float() first: repr of a numpy scalar is `np.float64(2.5)`, not SQL.
        lower = None if lo == 0 else f"{self.name} >= {float(self.values[lo])!r}"
        upper = None if hi == self.cuts else f"{self.name} <= {float(self.values[hi - 1])!r}"
        bounds = [b for b in (lower, upper) if b is not None]
        return " AND ".join(bounds) if bounds else f"{self.name} IS NOT NULL"


@dataclass(frozen=True)
class CategoricalColumn:
    """One categorical column. Each level is a predicate, masks materialized."""

    name: str
    size: int
    levels: list[str]
    masks: np.ndarray

    def extent(self, level: int) -> np.ndarray:
        return self.masks[level]

    def to_sql(self, level: int) -> str:
        return f"{self.name} = {self.levels[level]!r}"


def numeric_column(name: str, column: np.ndarray) -> NumericColumn:
    """Prepare a numeric column, excluding NaN from the ordering."""
    column = np.asarray(column, dtype=np.float64)
    present = np.flatnonzero(~np.isnan(column))
    order = present[np.argsort(column[present], kind="stable")].astype(np.int32)

    values, starts = np.unique(column[order], return_index=True)
    boundaries = np.append(starts, len(order)).astype(np.int64)

    missing = np.isnan(column)
    return NumericColumn(
        name=name,
        size=len(column),
        values=values,
        order=order,
        boundaries=boundaries,
        missing=missing,
    )


def categorical_column(name: str, column: np.ndarray) -> CategoricalColumn:
    """Prepare a categorical column, one mask per level."""
    column = np.asarray(column)
    levels = [level for level in np.unique(column) if level is not None]
    masks = (
        np.stack([column == level for level in levels])
        if levels
        else np.empty((0, len(column)), bool)
    )
    return CategoricalColumn(
        name=name, size=len(column), levels=[str(level) for level in levels], masks=masks
    )
