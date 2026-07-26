"""Parse and evaluate clired query syntax.

Queries name variables positionally as `v0`, `v1`, ... over the mineable
columns of one view, and combine bounds with `&`, `|` and parentheses:

    v1<0.333 & 1.0<v3 & v6<0.056
    ( ( 0.846<v0 & v7<0.4 ) | 0.033<v9<0.138 ) & v2<0.348

All comparisons are strict. A bound may appear on either side of the variable,
and a two-sided bound `a<vN<b` is a single literal rather than a conjunction.

Evaluating these against our own columns is what checks the extent machinery
independently of any search: a published query has a known row set, so a
disagreement localizes to discretization, tie handling or missing values.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from pans.mining import Description, Literal
from pans.mining import Junction as NamedJunction

BOOLEAN_TRUE = 1.0

TOKEN = re.compile(r"\s*(?:(?P<paren>[()&|])|(?P<var>v\d+)|(?P<num>-?\d+(?:\.\d+)?)|(?P<lt><))")


@dataclass(frozen=True)
class Bound:
    """`lower <= v{index} <= upper`, either bound optional.

    Both bounds are inclusive even though the syntax renders them with `<`.
    The bounds are chosen at values that occur in the column, so a strict
    reading makes literals like `1.0<v3` empty when 1.0 is the column maximum,
    and ReReMi does emit those. Reproducing published contingency counts
    confirms it: inclusive agrees on all 384 teeth redescriptions, and each of
    the other three readings agrees on none.
    """

    index: int
    lower: float | None
    upper: float | None

    def mask(self, columns: list[np.ndarray]) -> np.ndarray:
        values = columns[self.index]
        result = np.ones(len(values), dtype=bool)
        if self.lower is not None:
            result &= values >= self.lower
        if self.upper is not None:
            result &= values <= self.upper
        # NaN compares false either way; make that explicit for the
        # unbounded case, where no comparison would have excluded it.
        return result & ~np.isnan(values)


@dataclass(frozen=True)
class Junction:
    """`&` or `|` over two or more sub-queries."""

    op: str
    parts: list

    def mask(self, columns: list[np.ndarray]) -> np.ndarray:
        masks = [part.mask(columns) for part in self.parts]
        combine = np.logical_and if self.op == "&" else np.logical_or
        result = masks[0]
        for m in masks[1:]:
            result = combine(result, m)
        return result


def tokenize(text: str) -> list[str]:
    tokens, position = [], 0
    while position < len(text):
        match = TOKEN.match(text, position)
        if match is None:
            if text[position:].strip() == "":
                break
            raise ValueError(f"cannot tokenize {text[position:]!r} in {text!r}")
        tokens.append(match.group().strip())
        position = match.end()
    return tokens


def parse(text: str):
    """Parse a query into a tree of Bound and Junction nodes."""
    tokens = tokenize(text)
    if not tokens:
        raise ValueError(f"empty query: {text!r}")
    node, rest = _parse_disjunction(tokens)
    if rest:
        raise ValueError(f"trailing tokens {rest} in {text!r}")
    return node


def _parse_disjunction(tokens):
    parts, node = [], None
    node, tokens = _parse_conjunction(tokens)
    parts.append(node)
    while tokens and tokens[0] == "|":
        node, tokens = _parse_conjunction(tokens[1:])
        parts.append(node)
    return (parts[0] if len(parts) == 1 else Junction("|", parts)), tokens


def _parse_conjunction(tokens):
    parts = []
    node, tokens = _parse_atom(tokens)
    parts.append(node)
    while tokens and tokens[0] == "&":
        node, tokens = _parse_atom(tokens[1:])
        parts.append(node)
    return (parts[0] if len(parts) == 1 else Junction("&", parts)), tokens


def _parse_atom(tokens):
    if not tokens:
        raise ValueError("query ended where a term was expected")
    if tokens[0] == "(":
        node, tokens = _parse_disjunction(tokens[1:])
        if not tokens or tokens[0] != ")":
            raise ValueError("unbalanced parenthesis")
        return node, tokens[1:]
    return _parse_bound(tokens)


def _is_var(token: str) -> bool:
    return token.startswith("v") and token[1:].isdigit()


def _parse_bound(tokens):
    # var < num, or a bare variable
    if _is_var(tokens[0]):
        if len(tokens) >= 3 and tokens[1] == "<" and not _is_var(tokens[2]):
            return Bound(int(tokens[0][1:]), None, float(tokens[2])), tokens[3:]
        if len(tokens) >= 2 and tokens[1] == "<":
            raise ValueError(f"expected a number after `{tokens[0]} <`")
        # A bare variable is a Boolean column asserted true. Booleans are
        # carried as 0/1, so truth is the upper of the two values.
        return Bound(int(tokens[0][1:]), BOOLEAN_TRUE, None), tokens[1:]

    # num < var  [< num]
    if len(tokens) < 3 or tokens[1] != "<" or not _is_var(tokens[2]):
        raise ValueError(f"cannot parse bound at {tokens[:3]}")
    lower, index = float(tokens[0]), int(tokens[2][1:])
    if len(tokens) >= 5 and tokens[3] == "<" and not _is_var(tokens[4]):
        return Bound(index, lower, float(tokens[4])), tokens[5:]
    return Bound(index, lower, None), tokens[3:]


def evaluate(text: str, columns: list[np.ndarray]) -> np.ndarray:
    """Row mask for a query against positionally indexed columns."""
    return parse(text).mask(columns)


def to_description(text: str, column_names: Sequence[str]) -> Description:
    """Translate a query into a description over named columns.

    `column_names` must be the *mineable* columns of the view, in the order
    that produced the engine's input — narrower than the columns present, since
    identifiers, disabled columns and coordinates take no position in the
    numbering. Re-deriving this ordering independently is how findings get
    attributed to the wrong variables while staying syntactically valid.
    """

    def convert(node):
        if isinstance(node, Bound):
            if not 0 <= node.index < len(column_names):
                raise IndexError(f"v{node.index} outside the {len(column_names)} mineable columns")
            return Literal(column_names[node.index], node.lower, node.upper)
        return NamedJunction(
            "AND" if node.op == "&" else "OR",
            tuple(convert(part) for part in node.parts),
        )

    return convert(parse(text))
