"""Reading source tables and writing findings.

Cloud clients are imported inside functions so the rest of the package, and its
tests, do not depend on them.
"""

import json
import pathlib
import re
from collections.abc import Mapping, Sequence

import numpy as np

from pans.mining import Redescription

TABLE = re.compile(r"^[\w-]+\.[\w-]+\.[\w-]+$")
GCS = re.compile(r"^gs://([^/]+)/(.+)$")

# Columns that carry identity or geography rather than measurement. They are
# present in the extract and excluded from mining, which is the same distinction
# an engine's positional variable numbering makes.
NOT_MINEABLE = frozenset({"id", "identifier", "ids", "longitude", "latitude", "long", "lat"})


def read_spec(location: str, client=None) -> str:
    """Fetch a job spec from a bucket object or the local filesystem."""
    bucket = GCS.match(location)
    if not bucket:
        return pathlib.Path(location).read_text()

    from google.cloud import storage

    client = client or storage.Client()
    return client.bucket(bucket.group(1)).blob(bucket.group(2)).download_as_text()


def read_columns(
    source: str, client=None, read_as: str = ""
) -> tuple[dict[str, np.ndarray], list[str]]:
    """Load a BigQuery table as named float columns.

    Returns every numeric column, and separately the subset that is mineable.
    Non-numeric columns are dropped rather than encoded: turning labels into
    numbers silently invents an ordering that interval predicates would then
    treat as meaningful.
    """
    if not TABLE.match(source):
        raise ValueError(f"source must be project.dataset.table, got {source!r}")

    client = client or _bigquery_client(read_as)
    table = client.get_table(source)
    numeric = [
        field.name
        for field in table.schema
        if field.field_type in ("INTEGER", "FLOAT", "NUMERIC", "BIGNUMERIC", "BOOLEAN")
    ]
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
    mineable = [name for name in numeric if name.lower() not in NOT_MINEABLE]
    return columns, mineable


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
    found: Sequence[Redescription], source: str, resolved: Mapping[str, str]
) -> list[dict]:
    """Findings as records: SQL, statistics, and what produced them.

    Every record carries the resolved parameters. A finding separated from the
    configuration that produced it cannot be re-derived, and the configuration
    that matters is the resolved one.
    """
    records = []
    for rank, red in enumerate(sorted(found, key=lambda r: -r.jaccard), 1):
        left_only, right_only, both, neither = red.contingency
        records.append(
            {
                "rank": rank,
                "jaccard": red.jaccard,
                "support": red.support,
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
                "resolved_parameters": dict(resolved),
            }
        )
    return records


def write_records(destination: str, records: Sequence[Mapping], client=None) -> str:
    """Write findings to a bucket object or a BigQuery table."""
    bucket = GCS.match(destination)
    if bucket:
        return _write_gcs(bucket.group(1), bucket.group(2), records, client)
    if TABLE.match(destination):
        return _write_bigquery(destination, records, client)
    raise ValueError(
        f"destination must be gs://bucket/object or project.dataset.table, got {destination!r}"
    )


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
