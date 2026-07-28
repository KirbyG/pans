"""Load an uploaded CSV into BigQuery as a mineable table.

`pans.ingest` reads the clired reproduction format, which carries its own
metadata: a mask row naming which columns are enabled, type annotations on the
header, an identifier in the first column. An uploaded file has none of that —
a header row and data — so the schema has to be inferred from the values.

Autodetect is not the answer. BigQuery types a column STRING as soon as one
value fails to parse, so a numeric column with a single `N/A` becomes text and
drops out of mining silently. Here a column is numeric when *enough* of it
parses, and the stragglers become NULL, which is the same thing a missing value
already means.

The original column names are kept. `safe_name` rewrites them for BigQuery, and
a finding reported against `MEAN_HYP_1` when the customer's file said
`MEAN_HYP:1` is a finding they have to translate.
"""

import csv
import io
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from pans.ingest import safe_name

# A column has to be this numeric to be treated as a measurement. Below it, the
# non-numeric values are the content rather than the exceptions.
NUMERIC_SHARE = 0.9

# Values that mean "absent" often enough to be worth reading as NULL rather than
# as text. Anything else non-numeric counts against the share.
BLANK = frozenset({"", "na", "n/a", "nan", "null", "none", "-", "?", "."})

TRUE = frozenset({"true", "yes", "y", "t"})
FALSE = frozenset({"false", "no", "n", "f"})


class LoadError(ValueError):
    """The file cannot become a table."""


@dataclass(frozen=True)
class ColumnPlan:
    """What one CSV column becomes in BigQuery."""

    original: str
    name: str
    """`original` rewritten into a name BigQuery accepts."""
    kind: str
    """`FLOAT64` or `STRING`."""
    parsed: int = 0
    blank: int = 0
    rejected: int = 0
    """Values that were neither numeric nor blank, in a column kept numeric."""


@dataclass(frozen=True)
class LoadPlan:
    """The whole file's shape, decided before anything is written."""

    columns: list[ColumnPlan] = field(default_factory=list)
    rows: int = 0
    synthesised: bool = False
    """The file had no header row, so every name in `names` was invented.

    Said here rather than left to be recognised from the `column_N` shape of
    the names themselves. A reader that has to infer it from a pattern will
    also infer it about a customer whose own header happens to say `column_1`,
    and will stop inferring it the day the pattern changes. It matters because
    these names reach the customer inside SQL they are told they can run: the
    statement is correct, and `column_2` still means nothing to them unless
    someone says it is the second column of the file they sent.
    """

    @property
    def names(self) -> list[str]:
        return [c.name for c in self.columns]

    @property
    def renamed(self) -> dict[str, str]:
        """Safe name back to what the customer wrote, where they differ.

        Empty for a headerless file: nothing was renamed, because there was no
        name to rename. `synthesised` is what distinguishes that from a file
        whose header needed no rewriting at all.
        """
        return {c.name: c.original for c in self.columns if c.name != c.original}

    def schema(self) -> list[dict[str, str]]:
        """Schema in the JSON form BigQuery's load API takes."""
        return [{"name": c.name, "type": c.kind, "mode": "NULLABLE"} for c in self.columns]


def _number(value: str) -> float | None:
    """The value as a float, or None if it is not one.

    Handles the shapes a spreadsheet exports: thousands separators, a trailing
    percent sign, parenthesised negatives, and booleans — which are numeric for
    mining, since an interval predicate over 0/1 is exactly a membership test.
    """
    text = value.strip()
    if not text:
        return None
    low = text.lower()
    if low in TRUE:
        return 1.0
    if low in FALSE:
        return 0.0

    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    text = text.replace(",", "").rstrip("%").strip()
    try:
        number = float(text)
    except ValueError:
        return None
    return -number if negative else number


def plan(
    rows: Sequence[Sequence[str]], header: Sequence[str], synthesised: bool = False
) -> LoadPlan:
    """Decide each column's type from the values, before writing anything.

    `synthesised` comes from `read_csv`, which is the only caller that knows
    whether the names in `header` were read or invented.
    """
    if not header:
        raise LoadError("the file has no header row")

    seen: dict[str, int] = {}
    columns = []
    for index, original in enumerate(header):
        values = [row[index] if index < len(row) else "" for row in rows]
        blanks = sum(1 for v in values if v.strip().lower() in BLANK)
        numbers = sum(1 for v in values if _number(v) is not None)
        present = len(values) - blanks

        numeric = present > 0 and numbers >= NUMERIC_SHARE * present
        name = safe_name(original)
        # Two different originals can sanitize to one name; BigQuery would
        # reject the schema with a message naming neither of them.
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 0

        columns.append(
            ColumnPlan(
                original=original,
                name=name,
                kind="FLOAT64" if numeric else "STRING",
                parsed=numbers,
                blank=blanks,
                rejected=present - numbers if numeric else 0,
            )
        )

    if not any(c.kind == "FLOAT64" for c in columns):
        raise LoadError("no column parses as numeric, so there is nothing to mine")
    return LoadPlan(columns=columns, rows=len(rows), synthesised=synthesised)


def looks_like_data(row: Sequence[str]) -> bool:
    """Whether a row is values rather than column names.

    An instrument export often has no header at all — just numbers. Taking its
    first line as the header loses a row of data *and* names the columns after
    the values that happened to be in it, which is the kind of wrong that looks
    right in a schema listing.
    """
    cells = [c for c in row if c.strip()]
    return bool(cells) and all(_number(c) is not None for c in cells)


def read_csv(text: str) -> tuple[list[str], list[list[str]], bool]:
    """Header, rows, and whether the header had to be invented.

    The third value is returned rather than left to be recovered from the
    names, because this is the only point that actually knows.
    """
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    try:
        first = [cell.strip() for cell in next(reader)]
    except StopIteration as error:
        raise LoadError("the file is empty") from error

    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if looks_like_data(first):
        # Every cell is a number, so this is the first observation. Name the
        # columns positionally and keep the row.
        return [f"column_{i + 1}" for i in range(len(first))], [first, *rows], True
    if not rows:
        raise LoadError("the file has a header and no rows")
    return first, rows, False


def as_json_rows(plan: LoadPlan, rows: Sequence[Sequence[str]]) -> Iterator[dict]:
    """Rows in the form BigQuery's JSON load takes, typed by the plan."""
    for row in rows:
        record = {}
        for index, column in enumerate(plan.columns):
            raw = row[index] if index < len(row) else ""
            if column.kind == "FLOAT64":
                record[column.name] = _number(raw)
            else:
                text = raw.strip()
                record[column.name] = text or None
        yield record


TABLE_SUFFIX = re.compile(r"[^A-Za-z0-9_]+")


def table_name(project: str, dataset: str, stem: str) -> str:
    """A table id derived from a submission, safe to interpolate."""
    cleaned = TABLE_SUFFIX.sub("_", stem).strip("_") or "upload"
    return f"{project}.{dataset}.{cleaned}"


def load_csv(text: str, destination: str, client=None) -> LoadPlan:
    """Write the CSV to `destination` as a typed table. Returns the plan used."""
    from google.cloud import bigquery

    header, rows, synthesised = read_csv(text)
    decided = plan(rows, header, synthesised)

    client = client or bigquery.Client()
    job = client.load_table_from_json(
        list(as_json_rows(decided, rows)),
        destination,
        job_config=bigquery.LoadJobConfig(
            schema=[bigquery.SchemaField(c["name"], c["type"]) for c in decided.schema()],
            write_disposition="WRITE_TRUNCATE",
        ),
    )
    job.result()
    return decided
