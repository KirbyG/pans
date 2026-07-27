"""The job specification: what a caller hands the miner.

A spec names a table already in the warehouse, says which columns form which
view, and says where findings go. The miner never copies or uploads data — it
is given an address and reads in place.

    source: my-project.analytics.communities
    views:
      left:  {prefix: "census_"}
      right: {prefix: "crime_"}
    destination: gs://my-bucket/findings.jsonl
    parameters:
      min_support: 0.02

Views are resolved against the table's real schema rather than trusted, because
a view naming a column that does not exist, or two views claiming the same
column, produces findings that look valid and are not.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import yaml

from pans.mining import MiningParameters

TABLE = re.compile(r"^[\w-]+\.[\w-]+\.[\w-]+$")


class SpecError(ValueError):
    """The spec is malformed, or does not fit the table it names."""


@dataclass(frozen=True)
class ViewSpec:
    """How one view selects its columns.

    Exactly one of `columns`, `prefix` or `pattern` may be given, or `rest`,
    which takes every column the other view did not claim.
    """

    columns: tuple[str, ...] = ()
    prefix: str = ""
    pattern: str = ""
    rest: bool = False

    @classmethod
    def parse(cls, raw, where: str) -> "ViewSpec":
        if isinstance(raw, list):
            return cls(columns=tuple(str(c) for c in raw))
        if not isinstance(raw, dict):
            raise SpecError(f"{where}: expected a list of columns or a mapping")

        unknown = set(raw) - {"columns", "prefix", "pattern", "rest"}
        if unknown:
            raise SpecError(f"{where}: unknown keys {sorted(unknown)}")

        spec = cls(
            columns=tuple(str(c) for c in raw.get("columns", ())),
            prefix=str(raw.get("prefix", "")),
            pattern=str(raw.get("pattern", "")),
            rest=bool(raw.get("rest", False)),
        )
        given = [bool(spec.columns), bool(spec.prefix), bool(spec.pattern), spec.rest]
        if sum(given) != 1:
            raise SpecError(f"{where}: give exactly one of columns, prefix, pattern or rest")
        return spec

    def select(
        self,
        available: Sequence[str],
        claimed: Sequence[str],
        dropped: Mapping[str, str] | None = None,
    ) -> list[str]:
        if self.rest:
            return [c for c in available if c not in set(claimed)]
        if self.columns:
            missing = [c for c in self.columns if c not in set(available)]
            if missing:
                reasons = ", ".join(
                    f"{c} ({(dropped or {}).get(c, 'not in the table')})" for c in missing
                )
                raise SpecError(f"columns unavailable: {reasons}")
            return list(self.columns)
        if self.prefix:
            return [c for c in available if c.startswith(self.prefix)]
        return [c for c in available if re.search(self.pattern, c)]


@dataclass(frozen=True)
class JobSpec:
    source: str
    destination: str
    left: ViewSpec = field(default_factory=ViewSpec)
    right: ViewSpec = field(default_factory=ViewSpec)
    shared: bool = False
    """`views: all` — both sides drawn from every mineable column.

    Disjointness is then enforced per redescription rather than per view, which
    is strictly more general: a fixed partition bars every pair within a side,
    so a column redundant with one group must be assigned to it wholesale and
    loses its pairings with the other. `left` and `right` are unused in this
    mode. See `docs/unpartitioned.md`.
    """
    key: str = ""
    """Column the emitted `SELECT` returns. Resolved from the schema if unset."""
    status: str = ""
    """Where the run's terminal record goes. Defaults beside a bucket destination."""
    parameters: MiningParameters = field(default_factory=MiningParameters)
    read_as: str = ""
    """Service account to impersonate, for a table owned by another org."""

    def status_destination(self) -> str:
        """Where the terminal record goes, or `""` if nowhere.

        A run that fails writes no findings, so without this it ends in
        silence — and silence is indistinguishable from a run still going. A
        bucket destination gets a sibling by default; a table destination has
        no natural sibling, so that case has to say where.
        """
        if self.status:
            return self.status
        return f"{self.destination}.status.json" if self.destination.startswith("gs://") else ""

    def resolve_key(self, candidates: Sequence[str], columns: Sequence[str]) -> str:
        """The key column, or `""` meaning select every column.

        A wrong key makes every statement in the output fail to parse, so an
        explicit name is checked against the schema like the views are, and a
        guess is only made when exactly one column looks like a key. Selecting
        every column is worse to read and still runs, which a name that is not
        there does not.
        """
        if self.key:
            if self.key not in set(columns):
                raise SpecError(f"key column {self.key!r} is not in the table")
            return self.key
        return candidates[0] if len(candidates) == 1 else ""

    @classmethod
    def parse(cls, text: str) -> "JobSpec":
        try:
            raw = yaml.safe_load(text)
        except yaml.YAMLError as error:
            raise SpecError(f"not valid YAML: {error}") from error
        if not isinstance(raw, dict):
            raise SpecError("spec must be a mapping")

        for required in ("source", "destination", "views"):
            if required not in raw:
                raise SpecError(f"missing required key: {required}")
        if not TABLE.match(str(raw["source"])):
            raise SpecError(f"source must be project.dataset.table, got {raw['source']!r}")

        views = raw["views"]
        shared = isinstance(views, str)
        if shared and views.strip() != "all":
            raise SpecError(f'views as a string must be "all", got {views!r}')
        if not shared:
            if not isinstance(views, dict) or {"left", "right"} - set(views):
                raise SpecError('views must be "all", or a mapping with keys left and right')
            left = ViewSpec.parse(views["left"], "views.left")
            right = ViewSpec.parse(views["right"], "views.right")
            if left.rest and right.rest:
                raise SpecError("only one view may be rest")
        else:
            left = right = ViewSpec()

        supplied = raw.get("parameters") or {}
        allowed = set(MiningParameters.__dataclass_fields__)
        unknown = set(supplied) - allowed
        if unknown:
            raise SpecError(f"unknown parameters {sorted(unknown)}")

        return cls(
            source=str(raw["source"]),
            destination=str(raw["destination"]),
            left=left,
            right=right,
            shared=shared,
            key=str(raw.get("key", "")),
            status=str(raw.get("status", "")),
            parameters=MiningParameters(**supplied),
            read_as=str(raw.get("read_as", "")),
        )

    def resolve(
        self, mineable: Sequence[str], dropped: Mapping[str, str] | None = None
    ) -> tuple[list[str], list[str]]:
        """Which columns each view covers, checked against the real schema.

        Returns the two column lists. Raises rather than guessing when a view
        is empty or the two overlap, since either produces output that looks
        well formed and is not. `dropped` maps a column present in the table
        but not mineable to the reason, so naming one says which mistake it is.
        """
        # Both sides draw from the whole pool, and the overlap check below would
        # reject that — it is checking for an *accidental* overlap between two
        # views meant to be distinct. Here the overlap is the point, and the
        # miner enforces disjointness per redescription instead.
        if self.shared:
            if not mineable:
                raise SpecError(f"{self.source} has no mineable columns")
            return list(mineable), list(mineable)

        # A `rest` view is resolved second, so it can take what the other left.
        if self.right.rest:
            left = self.left.select(mineable, [], dropped)
            right = self.right.select(mineable, left, dropped)
        else:
            right = self.right.select(mineable, [], dropped)
            left = self.left.select(mineable, right, dropped)

        for name, chosen in (("left", left), ("right", right)):
            if not chosen:
                raise SpecError(f"view {name} matches no mineable column")

        overlap = sorted(set(left) & set(right))
        if overlap:
            raise SpecError(f"views overlap on {overlap}; they must be disjoint")

        return left, right

    def unassigned(self, mineable: Sequence[str]) -> list[str]:
        """Mineable columns neither view claims. Not an error, but worth saying."""
        left, right = self.resolve(mineable)
        return [c for c in mineable if c not in set(left) | set(right)]


def describe(
    spec: JobSpec, left: Sequence[str], right: Sequence[str], mineable: Sequence[str]
) -> str:
    """A line a caller can check their intent against before a long run."""
    idle = spec.unassigned(mineable)
    return f"{spec.source}: {len(left)} left + {len(right)} right of {len(mineable)} mineable" + (
        f", {len(idle)} unassigned" if idle else ""
    )
