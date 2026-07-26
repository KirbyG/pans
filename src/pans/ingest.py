"""Load clired-format view CSVs into BigQuery.

The format carries metadata inside the data file: the header names variables,
and an optional second row beginning `enabled_col` marks with T/F which of them
take part in mining. BigQuery autodetect handles neither -- it types every
column STRING because of the T/F row, and drops names containing characters it
disallows, which is most of them in these datasets.

So the header is parsed here and turned into an explicit schema, and the
enabled mask is kept as metadata rather than smuggled through as a row.
"""

import csv
import re
from dataclasses import dataclass
from pathlib import Path

ENABLED_MARKERS = ("enabled_col", "enabled_cols")
ID_COLUMNS = frozenset({"id", "identifier", "ids"})


@dataclass(frozen=True)
class ViewSchema:
    """Column layout of one view, as BigQuery needs it."""

    names: list[str]
    """BigQuery-safe column names, positionally aligned with the CSV."""
    original: list[str]
    """Names as written in the CSV, for reporting findings back readably."""
    enabled: list[bool]
    """Whether each column takes part in mining."""
    header_rows: int
    """Rows to skip on load: the header, plus the mask row if present."""

    def enabled_names(self) -> list[str]:
        return [n for n, on in zip(self.names, self.enabled, strict=True) if on]


def safe_name(name: str) -> str:
    """Rewrite a variable name into one BigQuery accepts.

    Names must be letters, digits and underscores, and may not lead with a
    digit. `MEAN_HYP:1` becomes `MEAN_HYP_1`.
    """
    cleaned = re.sub(r"\W+", "_", name.strip()).strip("_")
    if not cleaned:
        raise ValueError(f"column name {name!r} is empty once sanitized")
    return f"_{cleaned}" if cleaned[0].isdigit() else cleaned


def parse_view_header(path: Path) -> ViewSchema:
    """Read the header, and the enabled-column mask if the file carries one."""
    with path.open(newline="") as handle:
        rows = csv.reader(handle)
        try:
            header = next(rows)
        except StopIteration as exc:
            raise ValueError(f"{path} is empty") from exc
        following = next(rows, [])

    # A type annotation may be appended to the last header cell: `varN # type=B`.
    header = [cell.split("#")[0].strip() for cell in header]

    if following and following[0].strip() in ENABLED_MARKERS:
        flags = following[1:]
        if len(flags) != len(header) - 1:
            raise ValueError(
                f"{path}: mask has {len(flags)} flags for {len(header) - 1} non-identifier columns"
            )
        # The mask omits the leading identifier column, which is always kept.
        enabled = [True] + [flag.strip().upper() == "T" for flag in flags]
        header_rows = 2
    else:
        enabled = [True] * len(header)
        header_rows = 1

    return ViewSchema(
        names=[safe_name(cell) for cell in header],
        original=header,
        enabled=enabled,
        header_rows=header_rows,
    )


def bigquery_schema(schema: ViewSchema) -> list[dict[str, str]]:
    """Schema in `bq load` JSON form.

    Enabled columns are the mining variables and must be numeric, so a value
    that will not parse as a number is a data problem worth failing the load
    over. The identifier and any disabled columns are metadata of unspecified
    type -- the teeth dataset's disabled `folds_split_C` holds labels like
    `F:EU` -- so those are kept as STRING rather than dropped, since folds are
    useful for cross-validation later.
    """
    return [
        {
            "name": name,
            "type": "FLOAT64" if enabled and original.lower() not in ID_COLUMNS else "STRING",
            "mode": "NULLABLE",
        }
        for name, original, enabled in zip(
            schema.names, schema.original, schema.enabled, strict=True
        )
    ]
