"""A name for a finding that survives the run that produced it.

A finding leaves a run identified by `rank`, which is an ordering within one
run under one set of parameters. Move `min_support` a hundredth and rank 17 is
a different finding wearing the same number. Nothing in the record survives a
re-run, so nothing can be cited, fetched by id, compared across a parameter
sweep, or recognised as one already rejected.

The identity that means something is the pair of descriptions over the source
table. A digest over them gives an id two runs agree on when they found the
same thing over that table, which is exactly the property wanted for a citable
finding.

## What normalization does and does not equate

`normal_form` is the whole of the claim, and it is printable so that two ids
that disagree can be made to say why. It equates:

- **Commutativity.** `a AND b` and `b AND a`, at every level.
- **Associativity.** `AND(AND(a, b), c)` and `AND(a, b, c)`.
- **Side order.** A redescription is symmetric -- Jaccard is symmetric and the
  contingency table only swaps two cells -- so the sides are sorted rather than
  taken as left and right. A view assignment decides which side a column is
  drawn from; it does not make the finding a different finding.
- **Repetition.** A conjunct repeated is a conjunct.
- **Bounds on a repeated column under AND.** `x >= 1 AND x <= 3` written as two
  literals and as one are the same interval, and the emitted SQL for the two is
  character-identical. This is not tidying: it is what makes the digest taken
  from a parsed statement agree with the digest taken from the description that
  produced it.

It does not equate:

- **Equivalent thresholds.** `x <= 3` and `x <= 3.5` select the same rows when
  no value lies between, and no syntactic normalization can know that.
- **Intervals under OR.** A union of overlapping intervals is an interval; a
  union of disjoint ones is not, and merging only the first case would make the
  id depend on which case it was.
- **Findings over different tables.** The source is part of the digest. A run
  over a customer upload is named `...uploads.sub_<submission id>`, so the same
  predicate pair found in two uploads gets two ids -- correctly, because they
  are claims about two different tables. Re-runs compare because a table
  re-mined under a new version or new parameters keeps its name.
- **A finding whose column was renamed.** The name is built from column names,
  so renaming a column renames every finding drawn from it. `sub_36797b6a...`
  is in the corpus twice, before and after 0.2.4, and shares no id across the
  two: undoing the single rename `NumberofProtons` -> `AtomicNumber` recovers 7
  of 18, and the rest differ because the later table lost five columns the
  earlier one mined. See `notebooks/finding-identity.ipynb`.

`README.md` puts it plainly: "Extent closure and attribute disjointness are the
correct primitives." This is the syntactic identifier, the cheap and exact one
that fits in a URL. The extent-based one -- two findings select the same rows,
whatever they are written as -- needs a row identity that survives a re-read of
the table, and an unordered `SELECT` from the warehouse does not provide one.

There is still a second question a result list has to answer. `finding_id`
names a claim about one table, and it is the identifier to cite. `claim_id`
names the predicate pair without the source, and it is the identifier that
stops a search response spending eight slots on one fact when the same CSV was
uploaded eight times. It is not enough by itself: two unrelated customers can
both have a column called `age` and a cut at `age <= 30`, so search collapse is
gated by `table_fingerprint`, a digest of the source shape rather than of the
source name. That makes re-uploads of the same file collapse without claiming
that two customers' tables are one table.
"""

import hashlib
import json
import re

DIGEST_CHARACTERS = 16
"""Hex characters kept from the digest, 64 bits.

Long enough that a collision is not the thing that goes wrong first, short
enough to paste into a URL or a paper.
"""

# The emitted dialect, which is our own `to_sql` output and nothing wider: a
# column, a numeric bound or a null test. Anything else is a statement this
# module did not produce and will not guess at.
#
# The column is accepted quoted or bare because both spellings are ours.
# Backticks arrived in 0.2.7, when a column called `Group` was read by BigQuery
# as the start of GROUP BY; the 2,300 findings written before that release name
# their columns bare. Quoting is a property of the release that rendered the
# statement and not of the finding, so an id that changed with it would report
# every pre-0.2.7 finding as newly discovered.
ATOM = re.compile(
    r"^(?:`(?P<quoted>[^`]+)`|(?P<bare>[A-Za-z_]\w*))\s*"
    r"(?:(?P<operator><=|>=)\s*(?P<bound>[-+]?[\d.]+(?:[eE][-+]?\d+)?)|IS\s+NOT\s+NULL)$"
)


def finding_id(source: str, left, right) -> str:
    """A stable id for the pair of descriptions `left` and `right` over `source`."""
    return _digest(normal_form(source, left, right))


def finding_id_from_sql(source: str, left_sql: str, right_sql: str) -> str:
    """The same id, from a written record rather than from the run that wrote it.

    Findings already in a bucket carry their descriptions as SQL and nothing
    else, so indexing them means reading the id back out of the statement. The
    parser accepts only what `to_sql` emits, and `test_identity` asserts that
    both routes reach the same id for the same finding -- which is the only
    reason to trust a second route to an identifier at all.
    """
    return _digest(normal_form(source, parse_sql(left_sql), parse_sql(right_sql)))


def claim_id(left, right) -> str:
    """A stable id for the pair of descriptions, independent of source table."""
    return _digest(claim_form(left, right))


def claim_id_from_sql(left_sql: str, right_sql: str) -> str:
    """The source-free id, from written SQL rather than structured descriptions."""
    return _digest(claim_form(parse_sql(left_sql), parse_sql(right_sql)))


def normal_form(source: str, left, right) -> str:
    """The exact string the id is a digest of.

    Printable on purpose. An identifier whose disagreements cannot be
    inspected is an identifier that gets worked around rather than fixed.
    """
    return f"{json.dumps(source)}::{claim_form(left, right)}"


def claim_form(left, right) -> str:
    """The source-free canonical string for the pair of descriptions."""
    sides = sorted(_render(_normalize(side)) for side in (left, right))
    return f"{sides[0]}::{sides[1]}"


def table_fingerprint(columns, rows) -> str | None:
    """A digest of a table's shape, or `None` when no columns are known."""
    unique = sorted({str(column) for column in columns if column is not None})
    if not unique:
        return None
    return _digest(json.dumps({"columns": unique, "rows": rows}, sort_keys=True))


def parse_sql(clause: str):
    """A clause emitted by `to_sql`, back as a description.

    `AND` binds tighter than `OR` and `to_sql` parenthesises a junction nested
    inside another, so splitting on `OR` before `AND` recovers the tree that
    produced the string.
    """
    from pans.mining import Junction, Literal

    clause = clause.strip()
    if not clause:
        raise ValueError("empty clause")

    for operator in ("OR", "AND"):
        parts = _split(clause, operator)
        if len(parts) > 1:
            return Junction(operator, tuple(parse_sql(part) for part in parts))

    if _wrapped(clause):
        return parse_sql(clause[1:-1])

    atom = ATOM.match(clause)
    if not atom:
        raise ValueError(f"not a clause this package emits: {clause!r}")
    bound = atom.group("bound")
    return Literal(
        column=atom.group("quoted") or atom.group("bare"),
        lower=float(bound) if atom.group("operator") == ">=" else None,
        upper=float(bound) if atom.group("operator") == "<=" else None,
    )


def _split(clause: str, operator: str) -> list[str]:
    """Split on ` <operator> `, ignoring occurrences inside parentheses or backticks.

    Backticks are tracked because a column name is quoted precisely so that it
    may contain anything, and a table with a column called `A AND B` would
    otherwise be split through the middle of its own name.
    """
    parts, depth, quoted, start = [], 0, False, 0
    needle = f" {operator} "
    for index, character in enumerate(clause):
        if character == "`":
            quoted = not quoted
        elif quoted:
            continue
        elif character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth < 0:
                raise ValueError(f"unbalanced parentheses: {clause!r}")
        elif depth == 0 and clause.startswith(needle, index):
            parts.append(clause[start:index])
            start = index + len(needle)
    if depth or quoted:
        raise ValueError(f"unbalanced parentheses or backticks: {clause!r}")
    parts.append(clause[start:])
    return parts


def _wrapped(clause: str) -> bool:
    """Whether a leading `(` is closed by the trailing `)` rather than earlier.

    `(a) AND (b)` opens and closes twice and must keep both pairs; `(a OR b)`
    opens once and can be unwrapped. Only the second is a level of nesting.
    """
    if not (clause.startswith("(") and clause.endswith(")")):
        return False
    depth, quoted = 0, False
    for index, character in enumerate(clause):
        if character == "`":
            quoted = not quoted
        elif quoted:
            continue
        elif character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return index == len(clause) - 1
    return False


def _normalize(node) -> tuple:
    """A description as a canonical tree: `("lit", column, lower, upper)` or `(op, parts)`."""
    from pans.mining import Junction, Literal

    if isinstance(node, Literal):
        return ("lit", node.column, _bound(node.lower), _bound(node.upper))
    if not isinstance(node, Junction):
        raise TypeError(f"not a description: {node!r}")

    parts = []
    for part in node.parts:
        normalized = _normalize(part)
        # Associativity: a junction of the same operator is not a level.
        parts.extend(normalized[1] if normalized[0] == node.op else [normalized])

    if node.op == "AND":
        parts = _merge_intervals(parts)
    unique = {_render(part): part for part in parts}
    if len(unique) == 1:
        return next(iter(unique.values()))
    return (node.op, tuple(part for _, part in sorted(unique.items())))


def _merge_intervals(parts: list[tuple]) -> list[tuple]:
    """One literal per column under AND, bounds intersected.

    Two bounds on a column conjoined are one interval, and `to_sql` renders the
    two spellings identically, so a digest that told them apart would disagree
    with itself the moment it was taken from the written statement instead of
    from the description.
    """
    merged: dict[str, tuple] = {}
    order, others = [], []
    for part in parts:
        if part[0] != "lit":
            others.append(part)
            continue
        _, column, lower, upper = part
        if column not in merged:
            merged[column] = part
            order.append(column)
            continue
        _, _, held_lower, held_upper = merged[column]
        merged[column] = (
            "lit",
            column,
            _tighter(held_lower, lower, max),
            _tighter(held_upper, upper, min),
        )
    return [merged[column] for column in order] + others


def _tighter(held, incoming, choose):
    """The binding one of two optional bounds; `None` is no bound at all."""
    if held is None:
        return incoming
    if incoming is None:
        return held
    return choose(held, incoming)


def _bound(value) -> float | None:
    """A bound as a plain float, so `1` and `1.0` are one bound.

    `to_sql` writes `float(value)!r`, so this is the same normalization the
    emitted statement already applies.
    """
    return None if value is None else float(value)


def _render(node: tuple) -> str:
    if node[0] == "lit":
        _, column, lower, upper = node
        bounds = ("" if lower is None else repr(lower), "" if upper is None else repr(upper))
        return f"{json.dumps(column)}[{bounds[0]},{bounds[1]}]"
    operator, parts = node
    return f"{operator}({','.join(_render(part) for part in parts)})"


def _digest(canonical: str) -> str:
    return hashlib.sha256(canonical.encode()).hexdigest()[:DIGEST_CHARACTERS]
