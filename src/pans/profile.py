"""Describe a table's columns without letting any row leave the warehouse.

A partition proposer needs more than column names, and no values may travel.
What it gets instead are aggregates, rendered as a format specification per
column — precision, width and integrality in one token, alongside a range.

Precision is the part worth having, for two reasons names cannot supply.
Columns exported by the same instrument or pipeline share their rounding, so a
column recorded to three decimals sitting among columns recorded to zero came
from somewhere else. And rounding granularity separates reported from measured:
self-reported ages, weights and incomes pile up on multiples of five and ten;
instrument readings do not.

What leaves, in one paragraph: only columns the miner can read, which are the
numeric ones — no free text and no categorical labels. Counts and fractions
(cardinality, null rate, divisibility share) are aggregates at any table size.
Extrema are not: on a small table the maximum of a salary column is one
person's salary, so quantiles stand in below `SMALL_TABLE` rows and a column
with too few non-null values is not profiled at all.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

# Below this many rows, report quantiles rather than true extrema: the maximum
# of a short column is a single record wearing an aggregate's clothes.
SMALL_TABLE = 1000

# A column with fewer non-null values than this is not profiled. Its range and
# cardinality would describe a handful of individuals.
MIN_NON_NULL = 20

# How many decimal places to look for. Beyond this the reading is float noise
# rather than recorded precision.
MAX_DECIMALS = 6


@dataclass(frozen=True)
class ColumnProfile:
    """One column's shape, as aggregates."""

    name: str
    rows: int
    nulls: int
    distinct: int
    decimals: int
    """Most decimal places any value carries. The instrument fingerprint."""
    divisible_by_5: float
    """Share of non-null values landing on a multiple of five."""
    divisible_by_10: float
    low: float | None = None
    high: float | None = None
    integral: bool = False
    exact_bounds: bool = False
    """Whether `low`/`high` are true extrema or the 5th/95th percentiles."""

    @property
    def non_null(self) -> int:
        return self.rows - self.nulls

    @property
    def suppressed(self) -> bool:
        return self.non_null < MIN_NON_NULL

    @property
    def identifier_like(self) -> bool:
        """Every non-null value distinct, and whole — a key rather than a measurement.

        All-distinct alone is not the signal. Any continuous measurement is
        all-distinct on a small table: 52 of worldbank's 52 float columns are,
        across 217 countries, and none of them is a key. Requiring integrality
        is what separates an identifier from a reading with decimals.
        """
        return self.non_null > 0 and self.distinct == self.non_null and self.integral

    @property
    def reported_not_measured(self) -> bool:
        """Values pile up on round numbers, the way a person's answer does.

        Ten per cent of a smooth distribution lands on a multiple of ten by
        chance; two thirds does not happen without someone rounding.
        """
        return self.divisible_by_10 > 0.5 and not self.integral_small_range

    @property
    def integral_small_range(self) -> bool:
        """A code or a flag rather than a quantity, where roundness means nothing."""
        return self.integral and self.distinct <= 12

    def format_spec(self) -> str:
        """A Python format specification carrying width, precision, grouping."""
        if self.suppressed:
            return "{:>9}"
        width = max(len(f"{self.high or 0:,.0f}"), 6) + (self.decimals and self.decimals + 1)
        grouping = "," if (self.high or 0) >= 10_000 else ""
        return f"{{:>{min(width, 14)}{grouping}.{self.decimals}f}}"

    def render(self) -> str:
        """One line for the proposer: name, format, range, cardinality, nulls."""
        if self.suppressed:
            return f"{self.name:<28} suppressed: only {self.non_null} non-null values"
        spec = self.format_spec()
        low, high = spec.format(self.low or 0.0), spec.format(self.high or 0.0)
        bounds = "" if self.exact_bounds else " (p5-p95)"
        null_rate = self.nulls / self.rows if self.rows else 0.0
        return (
            f"{self.name:<28} {spec:<14} {low.strip()} … {high.strip()}{bounds}"
            f"   distinct {self.distinct:,}   null {null_rate:.1%}"
        )


@dataclass(frozen=True)
class TableProfile:
    """Every mineable column's shape, plus how it was measured."""

    source: str
    rows: int
    columns: list[ColumnProfile]
    sampled: bool = False
    """Whether the aggregates come from a sample rather than the whole table."""

    def render(self) -> str:
        header = f"{self.source}: {self.rows:,} rows, {len(self.columns)} numeric columns"
        if self.sampled:
            header += " (aggregates from a sample)"
        return "\n".join([header, *(c.render() for c in self.columns)])


def _decimals_expression(column: str) -> str:
    """SQL returning the decimal places a value carries, capped.

    Formatting to a fixed width and trimming zeros reads the *recorded*
    precision rather than the float's binary expansion, which would report
    seventeen places for a value someone typed as 0.1.
    """
    trimmed = f"RTRIM(FORMAT('%.{MAX_DECIMALS}f', `{column}`), '0')"
    return f"LENGTH({trimmed}) - STRPOS({trimmed}, '.')"


def profile_query(source: str, columns: Sequence[str], sample_percent: float = 0.0) -> str:
    """One query returning every column's aggregates as a single row.

    Built as one query rather than one per column because the cost is a scan,
    and a scan per column over a wide table is the same data read a hundred
    times.
    """
    if not columns:
        raise ValueError("no columns to profile")

    parts = ["COUNT(*) AS row_count"]
    for index, column in enumerate(columns):
        c = f"`{column}`"
        parts += [
            f"COUNTIF({c} IS NULL) AS n_{index}",
            f"COUNT(DISTINCT {c}) AS d_{index}",
            f"MAX({_decimals_expression(column)}) AS p_{index}",
            f"COUNTIF({c} = ROUND({c} / 5) * 5) AS f_{index}",
            f"COUNTIF({c} = ROUND({c} / 10) * 10) AS t_{index}",
            f"COUNTIF({c} = TRUNC({c})) AS i_{index}",
            f"MIN({c}) AS lo_{index}",
            f"MAX({c}) AS hi_{index}",
            f"APPROX_QUANTILES({c}, 20)[SAFE_OFFSET(1)] AS q5_{index}",
            f"APPROX_QUANTILES({c}, 20)[SAFE_OFFSET(19)] AS q95_{index}",
        ]
    sample = f" TABLESAMPLE SYSTEM ({sample_percent} PERCENT)" if sample_percent else ""
    return f"SELECT {', '.join(parts)} FROM `{source}`{sample}"  # noqa: S608


def profile_from_row(
    source: str, columns: Sequence[str], row: Mapping, sampled: bool = False
) -> TableProfile:
    """Turn the single aggregate row into per-column profiles."""
    rows = int(row["row_count"])
    exact = rows >= SMALL_TABLE

    profiles = []
    for index, column in enumerate(columns):
        nulls = int(row[f"n_{index}"] or 0)
        non_null = rows - nulls
        low = row[f"lo_{index}"] if exact else row[f"q5_{index}"]
        high = row[f"hi_{index}"] if exact else row[f"q95_{index}"]
        profiles.append(
            ColumnProfile(
                name=column,
                rows=rows,
                nulls=nulls,
                distinct=int(row[f"d_{index}"] or 0),
                decimals=max(int(row[f"p_{index}"] or 0), 0),
                divisible_by_5=(int(row[f"f_{index}"] or 0) / non_null) if non_null else 0.0,
                divisible_by_10=(int(row[f"t_{index}"] or 0) / non_null) if non_null else 0.0,
                low=None if low is None else float(low),
                high=None if high is None else float(high),
                integral=bool(non_null) and int(row[f"i_{index}"] or 0) == non_null,
                exact_bounds=exact,
            )
        )
    return TableProfile(source=source, rows=rows, columns=profiles, sampled=sampled)


def read_profile(
    source: str, columns: Sequence[str], client=None, read_as: str = "", sample_percent: float = 0.0
) -> TableProfile:
    """Profile `columns` of `source`. One scan; nothing but aggregates returned."""
    from pans.warehouse import _bigquery_client

    client = client or _bigquery_client(read_as)
    query = profile_query(source, columns, sample_percent)
    row = next(iter(client.query(query).result()))
    return profile_from_row(source, columns, row, sampled=bool(sample_percent))


def suggested_sample(rows: int, target: int = 200_000) -> float:
    """Percent to sample so a scan reads about `target` rows, or 0 for all of them.

    Precision and granularity are stable under sampling; cardinality is the
    field that degrades, which is why the profile records that it sampled.
    """
    if rows <= target:
        return 0.0
    return max(0.1, math.ceil(1000 * target / rows) / 10)
