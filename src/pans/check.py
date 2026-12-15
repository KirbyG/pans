"""Check a job spec against its table without mining.

    python -m pans.check spec.yaml

Resolving a spec needs the table's schema and its height; producing findings
needs its values as well, and only that is expensive. So the whole resolution a
run would use — which columns each view covers, which the table drops and why,
what the support parameters come to in rows, where findings would land — can be
printed in seconds against a table a run would take hours to scan.

What this cannot check is whether the destination is writable or the findings
are worth having. It checks the configuration, which is where the errors that
survive a multi-hour run and invalidate it live.
"""

import os
import sys
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass, field

from pans.spec import JobSpec, SpecError, ViewSpec
from pans.warehouse import TableSchema, check_destination

WIDTH = 96


@dataclass(frozen=True)
class Report:
    """What the check found, and whether the spec would run."""

    lines: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def __str__(self) -> str:
        body = list(self.lines)
        while body and not body[-1]:
            body.pop()
        if self.problems:
            body += ["", *(f"error: {problem}" for problem in self.problems)]
        return "\n".join(body)


def examine(spec: JobSpec, schema: TableSchema) -> Report:
    """The resolution a run would use, and everything wrong with it.

    Problems accumulate rather than raising at the first one. A caller fixing a
    spec wants every error the check can see; finding them one run at a time is
    the cost this exists to remove.
    """
    total = len(schema.numeric) + len(schema.non_numeric)
    lines = [
        schema.source,
        f"  {schema.rows:,} rows, {len(schema.mineable)} mineable of {total} columns",
        "",
    ]
    problems = []

    try:
        left, right = spec.resolve(schema.mineable, schema.dropped)
    except SpecError as error:
        left, right = [], []
        problems.append(str(error))

    if left and right and spec.shared:
        # One pool, so printing it twice would suggest a partition there is not.
        lines += _block("both sides", "every mineable column", left)
        lines.append("            disjointness enforced per redescription")
        lines.append("")
    elif left and right:
        lines += _block("left", _selector(spec.left), left)
        lines += _block("right", _selector(spec.right), right)
        idle = [c for c in schema.mineable if c not in set(left) | set(right)]
        if idle:
            lines += _block("unassigned", "", idle)
        lines.append("")

    if schema.dropped:
        by_reason: dict[str, list[str]] = {}
        for name, reason in schema.dropped.items():
            by_reason.setdefault(reason, []).append(name)
        for reason, names in sorted(by_reason.items()):
            lines += _block("dropped", reason, names)
        lines.append("")

    lines += _support(spec, schema, problems)

    try:
        key = spec.resolve_key(schema.key_candidates(), [*schema.numeric, *schema.non_numeric])
        lines.append(f"  key       {key or '* — no single column looks like one'}")
    except SpecError as error:
        problems.append(str(error))

    try:
        lines.append(f"  findings  {spec.destination} ({check_destination(spec.destination)})")
    except ValueError as error:
        problems.append(str(error))
    if spec.read_as:
        lines.append(f"  reading   as {spec.read_as}")

    return Report(lines=lines, problems=problems)


def _support(spec: JobSpec, schema: TableSchema, problems: list[str]) -> list[str]:
    """What the support parameters come to against this table, in rows.

    They are fractions in the spec and counts in the search, and the conversion
    is where a table too small for its configuration shows up: a floor above a
    ceiling admits nothing, and reports zero findings rather than an error.
    """
    if schema.rows == 0:
        problems.append(f"{schema.source} has no rows")
        return []

    floor, ceiling = spec.parameters.support_bounds(schema.rows)
    if floor >= ceiling:
        problems.append(
            f"no support window: a finding must cover at least {floor:,} rows and leave out"
            f" at least {schema.rows - ceiling:,}, which {schema.rows:,} rows cannot satisfy"
        )
        return []

    return [
        f"  support   a finding must cover {floor:,} to {ceiling:,} of {schema.rows:,} rows",
        f"            min_support {spec.parameters.min_support}, floor"
        f" {spec.parameters.min_support_floor}, min_uncovered {spec.parameters.min_uncovered}",
        "",
    ]


def _selector(view: ViewSpec) -> str:
    """How the view says which columns it wants, as written."""
    if view.rest:
        return "rest"
    if view.columns:
        return "named"
    if view.prefix:
        return f'prefix "{view.prefix}"'
    return f'pattern "{view.pattern}"'


def _block(label: str, note: str, columns: Sequence[str]) -> list[str]:
    head = f"  {label:<9} {note:<21} {len(columns)} column{'' if len(columns) == 1 else 's'}"
    return [
        head.rstrip(),
        *textwrap.wrap(
            ", ".join(columns), width=WIDTH, initial_indent=" " * 12, subsequent_indent=" " * 12
        ),
    ]


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    location = argv[0] if argv else os.environ.get("PANS_SPEC", "")  # DENV
    if not location:
        print("usage: pans.check <spec.yaml>, or set PANS_SPEC", file=sys.stderr)
        return 2

    from pans.warehouse import read_schema, read_spec

    try:
        spec = JobSpec.parse(read_spec(location))
    except (SpecError, OSError) as error:
        print(f"spec error: {error}", file=sys.stderr)
        return 2

    try:
        schema = read_schema(spec.source, read_as=spec.read_as)
    except Exception as error:  # noqa: BLE001 - the table is unreachable, and why is the message
        print(f"cannot read {spec.source}: {error}", file=sys.stderr)
        return 2

    report = examine(spec, schema)
    print(report)
    return 0 if report.ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
