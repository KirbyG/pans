"""Render findings for a person.

    python -m pans.report gs://bucket/findings.jsonl
    python -m pans.report gs://bucket/findings.jsonl --sql > findings.sql

A run writes JSONL: one record per redescription, carrying the SQL, the
statistics that qualify it, and the parameters that produced it. That is the
right shape for a program and the wrong shape for a reader, so the rendering
lives here rather than in the run. `docs/architecture.md` puts prose, ranking
and deduplication outside the service on purpose — a consumer that is a program
should not have to skip past them — and this module is one such consumer, not a
second output format of the miner.

Two renderings, because they are used differently. The digest is read: what was
found, how strong, over which columns. The script is run: the same findings as
executable SQL against the source table, comments carrying the statistics.
"""

import sys
import textwrap
from collections.abc import Mapping, Sequence

WIDTH = 88


def digest(records: Sequence[Mapping], key: str = "") -> str:
    """Findings as something to read, strongest first."""
    if not records:
        return "no redescriptions"

    lines = [_headline(records)]
    lines += [f"  {line}" for line in _parameter_lines(records[0])]
    lines.append("")
    for record in records:
        lines += _entry(record, key)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def script(records: Sequence[Mapping], key: str = "") -> str:
    """Findings as SQL to run, statistics carried in comments.

    Every statement is left on one line however long it gets. A wrapped query
    is no longer something a reader can copy into a console, which is the only
    reason this rendering exists.
    """
    if not records:
        return "-- no redescriptions\n"

    lines = [f"-- {_headline(records)}"]
    lines += [f"-- {line}" for line in _parameter_lines(records[0])]
    lines.append("")

    for record in records:
        left_only, right_only, both, neither = (
            record.get("left_only", 0),
            record.get("right_only", 0),
            record.get("both", 0),
            record.get("neither", 0),
        )
        lines += [
            f"-- #{record.get('rank', '?')} | Jaccard {record.get('jaccard', 0):.4f}"
            f" | support {both} | contingency {left_only}/{right_only}/{both}/{neither}"
            + ("" if record.get("attribute_disjoint", True) else " | SHARES COLUMNS"),
            f"-- left ({', '.join(record.get('left_columns', ()))})",
            _statement(record, record.get("left_sql", "TRUE"), key),
            f"-- right ({', '.join(record.get('right_columns', ()))})",
            _statement(record, record.get("right_sql", "TRUE"), key),
            "",
        ]
    return "\n".join(lines)


def _headline(records: Sequence[Mapping]) -> str:
    source = records[0].get("source", "an unnamed table")
    count = len(records)
    return f"{count} redescription{'' if count == 1 else 's'} from {source}"


def _entry(record: Mapping, key: str) -> list[str]:
    both = record.get("both", 0)
    rows = (
        both + record.get("left_only", 0) + record.get("right_only", 0) + record.get("neither", 0)
    )
    head = (
        f"#{record.get('rank', '?'):<3} Jaccard {record.get('jaccard', 0):.4f}"
        f"  support {both:,} of {rows:,}"
        f"  (left only {record.get('left_only', 0):,},"
        f" right only {record.get('right_only', 0):,})"
    )

    shared = sorted(set(record.get("left_columns", ())) & set(record.get("right_columns", ())))
    lines = [head]
    if shared:
        # A pair drawn from overlapping columns can be a restatement rather than
        # a finding, and that is the first thing a reader needs to know about it.
        lines.append(f"     shares {', '.join(shared)}")
    lines += [
        f"     left   {', '.join(record.get('left_columns', ()))}",
        f"     {_statement(record, record.get('left_sql', 'TRUE'), key)}",
        f"     right  {', '.join(record.get('right_columns', ()))}",
        f"     {_statement(record, record.get('right_sql', 'TRUE'), key)}",
    ]
    return lines


def _statement(record: Mapping, predicate: str, key: str) -> str:
    """One statement, using the key the run resolved unless told otherwise.

    `*` when the run could not identify one: a wider result still runs, and a
    guessed column name does not.
    """
    source = record.get("source", "")
    table = f"`{source}`" if source else "<source>"
    return f"SELECT {key or record.get('key') or '*'} FROM {table} WHERE {predicate};"


def _parameter_lines(record: Mapping) -> list[str]:
    """What the run resolved, wrapped.

    Taken from the first record because every record carries the same copy —
    findings are written with their configuration attached so that separating
    them cannot lose it.
    """
    parameters = record.get("resolved_parameters") or {}
    if not parameters:
        return []
    rendered = ", ".join(f"{name} {value}" for name, value in sorted(parameters.items()))
    return textwrap.wrap(rendered, width=WIDTH)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_sql = "--sql" in argv
    positional = [a for a in argv if not a.startswith("-")]
    if len(positional) != 1:
        print("usage: pans.report <findings.jsonl|project.dataset.table> [--sql]", file=sys.stderr)
        return 2

    from pans.warehouse import read_findings

    try:
        records = read_findings(positional[0])
    except (OSError, ValueError) as error:
        print(f"cannot read {positional[0]}: {error}", file=sys.stderr)
        return 2

    print(script(records) if as_sql else digest(records), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
