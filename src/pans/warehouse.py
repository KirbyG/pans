"""Reading source tables and writing findings.

Cloud clients are imported inside functions so the rest of the package, and its
tests, do not depend on them.
"""

import json
import pathlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from pans.mining import Redescription

TABLE = re.compile(r"^[\w-]+\.[\w-]+\.[\w-]+$")
GCS = re.compile(r"^gs://([^/]+)/(.+)$")

# Columns that carry identity or geography rather than measurement. They are
# present in the extract and excluded from mining, which is the same distinction
# an engine's positional variable numbering makes.
NOT_MINEABLE = frozenset({"id", "identifier", "ids", "longitude", "latitude", "long", "lat"})

# The subset of those that name an entity rather than a place. Geography is not
# mineable and is also not a key, so the two lists are not the same list.
IDENTIFIER = frozenset({"id", "identifier", "ids"})

# Types whose values an interval predicate can order. Everything else is dropped
# rather than encoded: turning labels into numbers silently invents an ordering
# those predicates would then treat as meaningful.
NUMERIC = frozenset({"INTEGER", "FLOAT", "NUMERIC", "BIGNUMERIC", "BOOLEAN"})


def read_spec(location: str, client=None) -> str:
    """Fetch a job spec from a bucket object or the local filesystem."""
    return read_text(location, client)


def read_text(location: str, client=None) -> str:
    """Fetch a bucket object or a local file as text."""
    bucket = GCS.match(location)
    if not bucket:
        return pathlib.Path(location).read_text()

    from google.cloud import storage

    client = client or storage.Client()
    return client.bucket(bucket.group(1)).blob(bucket.group(2)).download_as_text()


def read_findings(location: str, client=None) -> list[dict]:
    """Read back what a run wrote, from either destination form.

    `write_records` accepts a bucket object or a table, so a reader that
    handles one of them is a trap: the destination that works when the job is
    submitted stops working when the findings are collected.
    """
    if TABLE.match(location):
        return _read_bigquery_findings(location, client)

    records = [
        json.loads(line) for line in read_text(location, client).splitlines() if line.strip()
    ]
    return sorted(records, key=lambda record: record.get("rank", 0))


def _read_bigquery_findings(table: str, client=None) -> list[dict]:
    from google.cloud import bigquery

    client = client or bigquery.Client()
    rows = client.query(f"SELECT * FROM `{table}` ORDER BY rank").result()  # noqa: S608
    # `resolved_parameters` is a JSON string in a table and a mapping in a
    # bucket object, because a table column cannot hold an open-ended mapping.
    # The reader is given the same shape either way.
    records = []
    for row in rows:
        record = dict(row)
        parameters = record.get("resolved_parameters")
        if isinstance(parameters, str):
            record["resolved_parameters"] = json.loads(parameters)
        records.append(record)
    return records


@dataclass(frozen=True)
class TableSchema:
    """A table's shape, without its values."""

    source: str
    rows: int
    numeric: list[str] = field(default_factory=list)
    """Columns an interval predicate can range over."""
    non_numeric: list[str] = field(default_factory=list)
    mineable: list[str] = field(default_factory=list)
    """The numeric columns a view may claim, identity and geography removed."""

    def key_candidates(self) -> list[str]:
        """Columns that look like the table's entity key.

        Findings are `SELECT <key> FROM <table> WHERE <predicate>`, so a name
        guessed wrong makes every statement fail to parse. `NOT_MINEABLE`'s
        exact names miss the common `<something>_id` form, which is what all
        four reproduction tables use.
        """
        return [
            name
            for name in (*self.numeric, *self.non_numeric)
            if name.lower() in IDENTIFIER or name.lower().endswith("_id")
        ]

    @property
    def dropped(self) -> dict[str, str]:
        """Columns a view can name and not get, each with the reason.

        A spec naming one of these is a different mistake from a spec naming a
        column that is not there at all, and the caller can only tell which
        they made if the message says.
        """
        reasons = {name: "not numeric" for name in self.non_numeric}
        claimable = set(self.mineable)
        reasons.update(
            {name: "identity or geography" for name in self.numeric if name not in claimable}
        )
        return reasons


def read_schema(source: str, client=None, read_as: str = "") -> TableSchema:
    """The table's shape and height, without reading a row.

    Resolving a spec needs this; producing findings needs the values as well.
    Only the second is expensive, so separating them is what lets a spec be
    checked in seconds against a table a run would take hours to scan.
    """
    if not TABLE.match(source):
        raise ValueError(f"source must be project.dataset.table, got {source!r}")

    client = client or _bigquery_client(read_as)
    table = client.get_table(source)
    numeric = [field.name for field in table.schema if field.field_type in NUMERIC]
    return TableSchema(
        source=source,
        rows=table.num_rows or 0,
        numeric=numeric,
        non_numeric=[field.name for field in table.schema if field.field_type not in NUMERIC],
        mineable=[name for name in numeric if name.lower() not in NOT_MINEABLE],
    )


def read_columns(
    source: str, client=None, read_as: str = ""
) -> tuple[dict[str, np.ndarray], TableSchema]:
    """Load a BigQuery table as named float columns, with the schema they came from."""
    client = client or _bigquery_client(read_as)
    schema = read_schema(source, client=client)
    numeric = schema.numeric
    if not numeric:
        raise ValueError(f"{source} has no numeric columns")

    selected = ", ".join(f"`{name}`" for name in numeric)
    rows = list(client.query(f"SELECT {selected} FROM `{source}`").result())  # noqa: S608

    # Row by row rather than via a dataframe: it keeps pandas out of the image,
    # and NULL has to become NaN explicitly either way.
    columns = {
        name: np.array(
            [np.nan if row[name] is None else row[name] for row in rows], dtype=np.float64
        )
        for name in numeric
    }
    return columns, schema


def _bigquery_client(read_as: str = ""):
    """A client, impersonating another service account when asked.

    Reading a table owned by another organisation is a permissions question,
    not a data-movement one: the caller grants a service account read access
    and names it here, and nothing is copied.
    """
    from google.cloud import bigquery

    if not read_as:
        return bigquery.Client()

    import google.auth
    from google.auth import impersonated_credentials

    source, _ = google.auth.default()
    return bigquery.Client(
        credentials=impersonated_credentials.Credentials(
            source_credentials=source,
            target_principal=read_as,
            target_scopes=["https://www.googleapis.com/auth/cloud-platform"],
        )
    )


def as_records(
    found: Sequence[Redescription], source: str, resolved: Mapping[str, str], key: str = ""
) -> list[dict]:
    """Findings as records: SQL, statistics, and what produced them.

    Every record carries the resolved parameters. A finding separated from the
    configuration that produced it cannot be re-derived, and the configuration
    that matters is the resolved one.

    `rank` orders one run under one set of parameters and means nothing outside
    it; `finding_id` is the citable name that survives, taken from the
    descriptions and the source. `claim_id` is the source-free name used when a
    result list collapses repeated uploads of the same table. See
    `pans.identity` for what each does and does not equate.
    """
    from pans.identity import claim_id, finding_id

    records = []
    ranked = sorted(found, key=lambda r: -r.jaccard)
    extents = [red.left_extent & red.right_extent for red in ranked]
    groups = _redundancy_groups(extents, float(resolved.get("redundancy_threshold", 0.9)))
    identifiers = [finding_id(source, red.left, red.right) for red in ranked]

    for rank, red in enumerate(ranked, 1):
        left_only, right_only, both, neither = red.contingency
        group = groups[rank - 1]
        records.append(
            {
                "finding_id": identifiers[rank - 1],
                "claim_id": claim_id(red.left, red.right),
                "rank": rank,
                "jaccard": red.jaccard,
                "support": red.support,
                "redundancy_group": identifiers[group],
                "redundancy_group_size": groups.count(group),
                "left_only": left_only,
                "right_only": right_only,
                "both": both,
                "neither": neither,
                "left_sql": red.left.to_sql(),
                "right_sql": red.right.to_sql(),
                "left_columns": sorted(red.left.columns()),
                "right_columns": sorted(red.right.columns()),
                "attribute_disjoint": red.is_attribute_disjoint(),
                "source": source,
                # The run resolved this against the schema; a reader re-deriving
                # it could disagree, and the disagreement would be SQL that does
                # not parse.
                "key": key,
                "resolved_parameters": dict(resolved),
            }
        )
    return records


def _redundancy_groups(extents: Sequence[np.ndarray], threshold: float) -> list[int]:
    """Component representative per extent, as the highest-ranked member index."""
    parent = list(range(len(extents)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[max(left_root, right_root)] = min(left_root, right_root)

    for right, right_extent in enumerate(extents):
        for left in range(right):
            left_extent = extents[left]
            union_size = int((left_extent | right_extent).sum())
            overlap = int((left_extent & right_extent).sum()) / union_size if union_size else 0.0
            if overlap >= threshold:
                union(left, right)

    return [find(index) for index in range(len(extents))]


def write_status(location: str, record: Mapping, client=None) -> str:
    """Write a run's terminal record, to a bucket object or a local file.

    Written on every outcome, including the ones that produce no findings.
    Local paths are supported because the record is the thing a test wants to
    read back, and mocking a bucket to assert on it proves less than writing it.
    """
    body = json.dumps(dict(record), sort_keys=True, indent=1, default=str)
    bucket = GCS.match(location)
    if not bucket:
        path = pathlib.Path(location)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        return location

    from google.cloud import storage

    client = client or storage.Client()
    client.bucket(bucket.group(1)).blob(bucket.group(2)).upload_from_string(
        body, content_type="application/json"
    )
    return location


def check_destination(destination: str) -> str:
    """Name the form the destination takes, or raise saying it takes neither.

    Called before a run rather than at the write that ends it: a destination
    with a typo in it is the one configuration error that costs the whole job,
    since the findings are gone by the time the write refuses them.
    """
    if GCS.match(destination):
        return "bucket object"
    if TABLE.match(destination):
        return "BigQuery table"
    raise ValueError(
        f"destination must be gs://bucket/object or project.dataset.table, got {destination!r}"
    )


def read_membership(
    source: str,
    left_sql: str,
    right_sql: str,
    x: str,
    y: str,
    cap: int = 20_000,
    client=None,
    read_as: str = "",
) -> dict:
    """Which side of a redescription claims each row, on two plottable columns.

    A finding states that two descriptions select nearly the same rows. The
    contingency table says how nearly; it does not say *which* rows, and a
    reader has no way to check the claim against anything. This puts the rows
    back: for every row that carries both `x` and `y`, whether it is claimed by
    both descriptions, one, or neither.

    Rows missing either column cannot be placed and are counted rather than
    silently dropped — on a sparse trait table that is most of the population,
    and a plot that hides it flatters the finding.

    `cap` bounds what comes back, because this runs inside a job with a
    timeout; `plottable` is the true count either way, so a truncated plot can
    say so instead of looking complete.
    """
    client = client or _bigquery_client(read_as)

    # The clauses are the miner's own emitted SQL, not anything a customer
    # supplied, and they already ran against this table to produce the finding.
    query = f"""
        WITH scored AS (
          SELECT `{x}` AS x, `{y}` AS y,
            CASE WHEN ({left_sql}) AND ({right_sql}) THEN 'b'
                 WHEN ({left_sql}) THEN 'l'
                 WHEN ({right_sql}) THEN 'r'
                 ELSE 'n' END AS state
          FROM `{source}`
          WHERE `{x}` IS NOT NULL AND `{y}` IS NOT NULL
        )
        SELECT x, y, state, (SELECT COUNT(*) FROM scored) AS plottable
        FROM scored LIMIT {int(cap)}
    """  # noqa: S608 - the clauses come from the miner, the names from its schema
    rows = list(client.query(query).result())

    plottable = int(rows[0]["plottable"]) if rows else 0
    return {
        "x": x,
        "y": y,
        "plottable": plottable,
        "truncated": len(rows) < plottable,
        "points": [[float(r["x"]), float(r["y"]), r["state"]] for r in rows],
    }


def write_records(destination: str, records: Sequence[Mapping], client=None) -> str:
    """Write findings to a bucket object or a BigQuery table."""
    check_destination(destination)
    bucket = GCS.match(destination)
    if bucket:
        return _write_gcs(bucket.group(1), bucket.group(2), records, client)
    return _write_bigquery(destination, records, client)


def _write_gcs(bucket_name: str, object_name: str, records, client=None) -> str:
    from google.cloud import storage

    client = client or storage.Client()
    body = "\n".join(json.dumps(record, sort_keys=True) for record in records)
    blob = client.bucket(bucket_name).blob(object_name)
    blob.upload_from_string(body, content_type="application/x-ndjson")
    return f"gs://{bucket_name}/{object_name}"


def _write_bigquery(table: str, records, client=None) -> str:
    from google.cloud import bigquery

    client = client or bigquery.Client()
    rows = [
        {**record, "resolved_parameters": json.dumps(record["resolved_parameters"], sort_keys=True)}
        for record in records
    ]
    job = client.load_table_from_json(
        rows,
        table,
        job_config=bigquery.LoadJobConfig(write_disposition="WRITE_TRUNCATE", autodetect=True),
    )
    job.result()
    return table
