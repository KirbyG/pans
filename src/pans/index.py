"""Findings as a table, so that searching them is a query.

A run writes its findings as JSONL to `gs://spile-pans-findings/jobs/<run>/`.
Answering "which runs found something above Jaccard 0.9 on a column called
`Density`" against that layout means listing every prefix, downloading every
object and parsing all of them. Fine for one report; not a search (#29).

The findings are already relational -- flat, typed, and the same shape every
time -- so this puts them in a table beside the tables they were mined from,
where the joins that answer interesting questions live.

The index may hold private runs, because `backfill` and `write` mirror the
bucket. Reads fail closed: a run is served only when its status says
`public: true` or its source table is in `PUBLIC_SOURCES`. Everything else is
private, including records with no public marker.

## Two tables, because a run is an entity and a finding is an entity

`resolved_parameters` is repeated on all 2,339 findings in the bucket and again
in each `status.json`. The run is what has parameters, so here it is a column of
`runs` and not of `findings`. `source` is denormalized onto `findings` anyway:
it is one short string, and filtering by table is the query that gets asked.

`runs` also carries the runs that produced nothing. What has been mined is a
different question from what was found, and a run that failed is an answer to
the first.

## This is the reports layer and stays there

`docs/architecture.md` stops the outer surface at SQL, and #24 splits raw from
reports on an access argument rather than a tidiness one. This table holds
findings and statistics -- descriptions of a customer's table, never a row of
it. Indexing findings does not license indexing the rows behind them, and
nothing here reads the source table.

## The JSONL stays the original

It is the artifact a customer is handed and the thing the reproduction tests
read. This index is derived, and `backfill` rebuilds it from the bucket, so it
can be dropped and made again without asking the miner for anything.
"""

import json
import os
import re
import sys
from collections.abc import Iterator, Mapping, Sequence

FINDINGS_TABLE = "spile-372020.results.findings"  # DENV
RUNS_TABLE = "spile-372020.results.runs"  # DENV
if os.environ.get("SPILE_ALPHA") == "dev":  # DENV
    FINDINGS_TABLE = "spile-372020.uploads_dev.alpha_findings"  # DENV
    RUNS_TABLE = "spile-372020.uploads_dev.alpha_runs"  # DENV
FINDINGS_PREFIX = "gs://spile-pans-findings/jobs/"

RUN_FROM_PREFIX = re.compile(r"jobs/([^/]+)/")

# The public reference datasets, by exact table name. A stopgap, and readable
# as one: it asserts at the boundary what #43 wants established at ingest, where
# public would propagate from raw through ore to reports rather than being
# checked on the way out.
#
# Whole names rather than prefixes, because a prefix is a rule about strings and
# this is a list of tables. `sub_` names are a submission id with the dashes
# removed, so an eight-character prefix names nothing and would silently match
# nothing -- which fails closed, but by accident rather than by design.
#
# Covers 22 of the 42 indexed runs, checked 2026-07-31. The other 20 are
# customer uploads, tables of unknown provenance, and one- and two-row test
# submissions, and none of them is served.
PUBLIC_SOURCES = frozenset(
    {
        "spile-372020.uploads.gtex_brain_peripheral",
        "spile-372020.uploads.sub_02d35b85442d4ddf8a9d0baaeb83bbe8",
        "spile-372020.uploads.sub_11b38126d07448a4bc866d594157f273",
        "spile-372020.uploads.sub_34be009cb9a841d4a42867aa32f7aff0",
        "spile-372020.uploads.sub_34ec218b88c041be98642bd6a22e583f",
        "spile-372020.uploads.sub_36797b6a01c24cc98ac16c8d412f08c4",
        "spile-372020.uploads.sub_492c1d00bee3469095738c13316dd3db",
        "spile-372020.uploads.sub_575434d5cb9141f69a394a4c31686737",
        "spile-372020.uploads.sub_582ce7e160ae46cfabcd8acd296a0dec",
        "spile-372020.uploads.sub_61bbf31069704e84b9b8869ee7a0ac1d",
        "spile-372020.uploads.sub_63368a4d7f0342999f20e606feb454f7",
        "spile-372020.uploads.sub_675d5588fb274b36a44d8648311d8865",
        "spile-372020.uploads.sub_765e2d7ea38545f28282f825e41a095a",
        "spile-372020.uploads.sub_7f704006f7644fbcb032e8fc735fbc11",
        "spile-372020.uploads.sub_84050730912143b49f9ab0085c3d324f",
        "spile-372020.uploads.sub_a157d80f466942e3b09560d7464a1a98",
        "spile-372020.uploads.sub_a2af8ade85374922a7d2a3567c65a1df",
        "spile-372020.uploads.sub_ee613da5568e459e833019b552041756",
        "spile-372020.uploads.sub_f05e752b23784683a7ea1fa20b869c1c",
        "spile-372020.uploads.sub_f52ef62af8564c598fad13c46c692ac3",
        "spile-372020.uploads.sub_f9f4f37d19eb4b06b9b30ae90a897735",
    }
)

# Explicit rather than autodetected. A schema inferred per load drifts with
# whatever that batch happened to contain -- a run with no findings infers
# nothing at all -- and this table is the surface something else searches.
FINDINGS_SCHEMA = [
    ("finding_id", "STRING", "REQUIRED"),
    ("claim_id", "STRING", "REQUIRED"),
    ("run", "STRING", "REQUIRED"),
    ("source", "STRING", "REQUIRED"),
    ("rank", "INTEGER", "NULLABLE"),
    ("jaccard", "FLOAT", "NULLABLE"),
    ("support", "INTEGER", "NULLABLE"),
    ("redundancy_group", "STRING", "NULLABLE"),
    ("redundancy_group_size", "INTEGER", "NULLABLE"),
    ("left_only", "INTEGER", "NULLABLE"),
    ("right_only", "INTEGER", "NULLABLE"),
    ("both", "INTEGER", "NULLABLE"),
    ("neither", "INTEGER", "NULLABLE"),
    ("left_sql", "STRING", "NULLABLE"),
    ("right_sql", "STRING", "NULLABLE"),
    ("left_columns", "STRING", "REPEATED"),
    ("right_columns", "STRING", "REPEATED"),
    ("attribute_disjoint", "BOOLEAN", "NULLABLE"),
]

if os.getenv("SPILE_ALPHA") == "dev":  # DENV
    FINDINGS_SCHEMA.extend([  # DENV
        ("left_text", "STRING", "NULLABLE"), ("right_text", "STRING", "NULLABLE")  # DENV
    ])

RUNS_SCHEMA = [
    ("run", "STRING", "REQUIRED"),
    ("source", "STRING", "NULLABLE"),
    ("rows", "INTEGER", "NULLABLE"),
    ("public", "BOOLEAN", "NULLABLE"),
    ("table_fingerprint", "STRING", "NULLABLE"),
    ("key", "STRING", "NULLABLE"),
    ("outcome", "STRING", "NULLABLE"),
    ("error", "STRING", "NULLABLE"),
    ("findings", "INTEGER", "NULLABLE"),
    ("written", "STRING", "NULLABLE"),
    ("indexed_at", "TIMESTAMP", "NULLABLE"),
    ("elapsed_seconds", "FLOAT", "NULLABLE"),
    ("left_columns", "STRING", "REPEATED"),
    ("right_columns", "STRING", "REPEATED"),
    ("unassigned_columns", "STRING", "REPEATED"),
    # Lifted out of `resolved_parameters` because they are the ones a reader is
    # misled by not knowing (#30): they decide what counted as a finding at all.
    ("engine", "STRING", "NULLABLE"),
    ("pans_version", "STRING", "NULLABLE"),
    ("min_support", "STRING", "NULLABLE"),
    ("min_support_entities", "INTEGER", "NULLABLE"),
    ("min_uncovered", "STRING", "NULLABLE"),
    ("redundancy_threshold", "STRING", "NULLABLE"),
    ("max_support_entities", "INTEGER", "NULLABLE"),
    # The whole mapping as written, so nothing is lost to the lifting above.
    ("resolved_parameters", "STRING", "NULLABLE"),
]

LIFTED = ("engine", "pans_version", "min_support", "min_uncovered", "redundancy_threshold")
LIFTED_INTEGER = ("min_support_entities", "max_support_entities")


def public_run(status: Mapping) -> bool:
    """Whether a run is positively known to be public."""
    if "public" in status:
        return bool(status.get("public"))
    return status.get("source") in PUBLIC_SOURCES


def row_names(schema: Sequence[tuple]) -> set[str]:
    """The column names a schema declares."""
    return {name for name, _, _ in schema}


def finding_rows(run: str, records: Sequence[Mapping], source: str = "") -> list[dict]:
    """Findings from one run as index rows, ids filled in where absent.

    Everything written before `pans.identity` existed has no `finding_id`, and
    the id is derivable from what those records do carry -- which is the reason
    the parser in that module exists. The SQL kept in the derived index is
    parsed and rendered again so pre-quoting records keep their identity while
    reserved-word columns become executable BigQuery identifiers. The bucket
    artifact remains exactly as written.
    """
    from pans.identity import claim_id_from_sql, finding_id_from_sql

    rows = []
    for record in records:
        table = record.get("source") or source
        left_sql, right_sql = record.get("left_sql", ""), record.get("right_sql", "")
        identifier = record.get("finding_id") or finding_id_from_sql(
            table, left_sql, right_sql
        )
        claim_identifier = record.get("claim_id") or claim_id_from_sql(left_sql, right_sql)
        indexed_left_sql, indexed_right_sql = _indexed_sql(left_sql), _indexed_sql(right_sql)
        rows.append(
            {
                "finding_id": identifier,
                "claim_id": claim_identifier,
                "run": run,
                "source": table,
                "rank": _integer(record.get("rank")),
                "jaccard": _number(record.get("jaccard")),
                "support": _integer(record.get("support")),
                "redundancy_group": record.get("redundancy_group"),
                "redundancy_group_size": _integer(record.get("redundancy_group_size")),
                "left_only": _integer(record.get("left_only")),
                "right_only": _integer(record.get("right_only")),
                "both": _integer(record.get("both")),
                "neither": _integer(record.get("neither")),
                "left_sql": indexed_left_sql,
                "right_sql": indexed_right_sql,
                "left_columns": list(record.get("left_columns") or ()),
                "right_columns": list(record.get("right_columns") or ()),
                "attribute_disjoint": record.get("attribute_disjoint"),
            }
        )
    return rows


def _indexed_sql(clause):
    """The clause to store in the derived index, repaired when it is our dialect."""
    if not isinstance(clause, str):
        return clause

    from pans.identity import parse_sql

    try:
        return parse_sql(clause).to_sql()
    except ValueError:
        return clause


def run_row(run: str, status: Mapping) -> dict:
    """A run's terminal record as one index row.

    Takes `status.json` as written by `pans.job`. A run that failed still gets
    a row: what has been mined is a different question from what was found.
    """
    parameters = status.get("resolved_parameters") or {}
    from pans.identity import table_fingerprint

    left_columns = list(status.get("left_columns") or ())
    right_columns = list(status.get("right_columns") or ())
    unassigned_columns = list(status.get("unassigned_columns") or ())
    source_rows = _integer(status.get("rows"))
    source = status.get("source")
    row = {
        "run": run,
        "source": source,
        "rows": source_rows,
        "public": public_run(status),
        "table_fingerprint": table_fingerprint(
            [*left_columns, *right_columns, *unassigned_columns], source_rows
        ),
        "key": status.get("key"),
        "outcome": status.get("outcome"),
        "error": status.get("error"),
        "findings": _integer(status.get("findings")),
        "written": status.get("written"),
        "indexed_at": status.get("indexed_at"),
        "elapsed_seconds": _number(status.get("elapsed_seconds")),
        "left_columns": left_columns,
        "right_columns": right_columns,
        "unassigned_columns": unassigned_columns,
        "resolved_parameters": json.dumps(parameters, sort_keys=True) if parameters else None,
    }
    row.update({name: parameters.get(name) for name in LIFTED})
    row.update({name: _integer(parameters.get(name)) for name in LIFTED_INTEGER})
    return row


def collect(prefix: str = FINDINGS_PREFIX, client=None) -> Iterator[tuple[str, dict, list[dict]]]:
    """Every run under a bucket prefix, as `(run, status, findings)`.

    Yields runs with a status and no findings, which are the failures and the
    successful runs that found nothing. Skips prefixes with neither, since a
    prefix holding only a spec is a submission that never reached the miner.
    """
    from pans.warehouse import GCS

    location = GCS.match(prefix)
    if not location:
        raise ValueError(f"prefix must be gs://bucket/path, got {prefix!r}")

    from google.cloud import storage

    client = client or storage.Client()
    bucket, path = location.group(1), location.group(2)

    found: dict[str, dict] = {}
    for blob in client.list_blobs(bucket, prefix=path):
        run = RUN_FROM_PREFIX.search(blob.name)
        name = blob.name.rsplit("/", 1)[-1]
        if not run or name not in ("findings.jsonl", "findings.jsonl.status.json"):
            continue
        found.setdefault(run.group(1), {})[name] = blob

    for run, blobs in sorted(found.items()):
        status = {}
        if "findings.jsonl.status.json" in blobs:
            status = json.loads(blobs["findings.jsonl.status.json"].download_as_text())
        records = []
        if "findings.jsonl" in blobs:
            text = blobs["findings.jsonl"].download_as_text()
            records = [json.loads(line) for line in text.splitlines() if line.strip()]
        yield run, status, records


def rows_for(run: str, status: Mapping, records: Sequence[Mapping]) -> tuple[dict, list[dict]]:
    """One run's pair of row sets.

    The source is taken from the status when it has one and from the findings
    otherwise: a run predating a field in the record still has the table name on
    every finding it wrote.
    """
    source = status.get("source") or (records[0].get("source", "") if records else "")
    row = run_row(
        run, {**status, "source": source, "findings": status.get("findings", len(records))}
    )
    return row, finding_rows(run, records, source)


def write(runs: Sequence[Mapping], findings: Sequence[Mapping], client=None, replace=False) -> dict:
    """Load rows into the two index tables, creating them if they are absent.

    `replace` truncates, which is what a backfill from the bucket wants: the
    index is derived, so rebuilding it whole is always correct and always
    cheaper to reason about than reconciling it.
    """
    from google.cloud import bigquery

    client = client or bigquery.Client()
    written = {}
    for table, schema, rows in (
        (RUNS_TABLE, RUNS_SCHEMA, runs),
        (FINDINGS_TABLE, FINDINGS_SCHEMA, findings),
    ):
        if not rows:
            written[table] = 0
            continue
        job = client.load_table_from_json(
            list(rows),
            table,
            job_config=bigquery.LoadJobConfig(
                schema=[bigquery.SchemaField(*field) for field in schema],
                write_disposition="WRITE_TRUNCATE" if replace else "WRITE_APPEND",
            ),
        )
        job.result()
        written[table] = len(rows)
    return written


def backfill(prefix: str = FINDINGS_PREFIX, storage_client=None, bigquery_client=None) -> dict:
    """Rebuild the whole index from the bucket."""
    runs, findings = [], []
    for run, status, records in collect(prefix, storage_client):
        row, finding = rows_for(run, status, records)
        runs.append(row)
        findings.extend(finding)
    return write(runs, findings, bigquery_client, replace=True)


# Every read joins `runs`, because a finding without the run behind it is a
# confident predicate about a table the reader has never seen (#30). The join
# is what makes provenance a property of the query rather than of the caller
# remembering to ask for it.
PROVENANCE = """
    f.finding_id, f.claim_id, f.run, f.source, f.rank, f.jaccard, f.support,
    f.redundancy_group, f.redundancy_group_size,
    f.left_only, f.right_only, f.both, f.neither,
    f.left_sql, f.right_sql, f.left_columns, f.right_columns, f.attribute_disjoint,
    r.key, r.rows AS source_rows, r.table_fingerprint, r.engine, r.pans_version,
    r.min_support, r.min_support_entities, r.min_uncovered, r.redundancy_threshold,
    r.resolved_parameters
"""

if os.getenv("SPILE_ALPHA") == "dev":  # DENV
    PROVENANCE += ", f.left_text, f.right_text"  # DENV

# `STRPOS` rather than `LIKE`: a column called `body_longevity_yr` is full of
# underscores, and under LIKE every one of them is a single-character wildcard.
# Exact substring is what a caller typing a column name means.
MATCHES = """
    EXISTS (SELECT 1 FROM UNNEST(f.left_columns) c WHERE STRPOS(LOWER(c), @needle) > 0)
    OR EXISTS (SELECT 1 FROM UNNEST(f.right_columns) c WHERE STRPOS(LOWER(c), @needle) > 0)
    OR STRPOS(LOWER(f.left_sql), @needle) > 0
    OR STRPOS(LOWER(f.right_sql), @needle) > 0
"""


def search(
    query: str = "",
    min_jaccard: float = 0.0,
    min_support: int = 0,
    source: str = "",
    run: str = "",
    limit: int = 20,
    attribute_disjoint_only: bool = True,
    respect_run_floor: bool = True,
    client=None,
) -> list[dict]:
    """Distinct findings matching a column or clause substring, strongest first.

    `query` is matched against the column names on either side and against the
    emitted SQL, which is what a caller who knows a column name but not a
    predicate can actually supply.

    One row per `finding_id`. A redescription is symmetric and `GreedyMiner`
    emits both orderings, so 437 of the 2,339 findings in the bucket are the
    mirror of another finding in the same run -- 381 of 1,159 in the worst one,
    where rank 1 and rank 2 are one finding written twice. Returning both is
    telling a model the same thing twice and letting it count that as
    corroboration. Deduplication is one of the four things a stable id was for
    (#32); `get_finding` is where the individual occurrences remain visible.

    One row per claim and table shape, too, because `finding_id` carries the
    source and the same CSV uploaded twice is two sources. Measured over the
    index on 2026-07-31 (2,339 findings, 34 runs): the strongest 25 under
    `finding_id` contain 18 distinct predicate pairs and 13 distinct
    column-set pairs, the repetition being eight uploads of one periodic table
    that each rediscover `NumberofProtons <= 42.0` against
    `SpecificHeat >= 0.248` at Jaccard 1.0. Partitioning on `claim_id` and the
    table fingerprint instead returns 25 distinct predicate pairs and 25
    distinct column-set pairs; corpus-wide it collapses 1,902 finding ids to
    1,549 keys. `notebooks/index-redundancy.ipynb` is where those were counted.

    The fingerprint is what keeps the collapse to re-uploads of one file: two
    unrelated customers can both have an `age` column cut at 30, and merging
    those would be claiming their tables are one table.

    This does not make a result list 25 *distinct* findings, and the same
    notebook measures the gap. On run `ee613da5` all 25 returned findings share
    an extent -- every one of the 300 pairs overlaps above 0.8, median pairwise
    Jaccard 0.933 -- so collapsing at 0.9 leaves one. Extent overlap is the
    redundancy `README.md` assigns to the miner, and no digest over written SQL
    reaches it.

    Two filters default to on because `docs/architecture.md` puts anything
    mechanically enforceable below the interpretive layer, "where it cannot be
    reasoned away by something generating explanations":

    - `attribute_disjoint_only` drops pairs whose sides share a column, which
      can be a restatement rather than a finding. Nothing in the bucket is
      currently non-disjoint, so this costs nothing today and is a floor for
      what arrives later.
    - `respect_run_floor` drops findings below the support floor their own run
      resolved. All 2,339 satisfy it, so it is a consistency check rather than
      a filter -- and the moment it stops being one, that is drift worth
      catching rather than serving.

    Both are arguments here and neither is at the tool boundary, where they are
    fixed on.
    """
    from google.cloud import bigquery

    client = client or bigquery.Client()
    statement = f"""
        SELECT {PROVENANCE},
               ARRAY_AGG(STRUCT(
                   f.run AS run, f.source AS source,
                   f.jaccard AS jaccard, f.support AS support
               )) OVER (PARTITION BY f.claim_id, r.table_fingerprint) AS also_found_in
        FROM `{FINDINGS_TABLE}` f
        JOIN `{RUNS_TABLE}` r USING (run)
        WHERE f.jaccard >= @min_jaccard
          AND r.public
          AND f.support >= @min_support
          AND (@source = '' OR f.source = @source)
          AND (@run = '' OR f.run = @run)
          AND (@needle = '' OR ({MATCHES}))
          AND (NOT @attribute_disjoint_only OR f.attribute_disjoint)
          AND (NOT @respect_run_floor OR f.support >= IFNULL(r.min_support_entities, 0))
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY f.claim_id, r.table_fingerprint
            ORDER BY f.jaccard DESC, f.support DESC, f.rank
        ) = 1
        ORDER BY f.jaccard DESC, f.support DESC
        LIMIT @limit
    """  # noqa: S608 - table names are module constants; every value is bound
    return _rows(
        client,
        statement,
        [
            bigquery.ScalarQueryParameter("needle", "STRING", query.strip().lower()),
            bigquery.ScalarQueryParameter("min_jaccard", "FLOAT64", float(min_jaccard)),
            bigquery.ScalarQueryParameter("min_support", "INT64", int(min_support)),
            bigquery.ScalarQueryParameter("source", "STRING", source),
            bigquery.ScalarQueryParameter("run", "STRING", run),
            bigquery.ScalarQueryParameter("limit", "INT64", int(limit)),
            bigquery.ScalarQueryParameter(
                "attribute_disjoint_only", "BOOL", bool(attribute_disjoint_only)
            ),
            bigquery.ScalarQueryParameter("respect_run_floor", "BOOL", bool(respect_run_floor)),
        ],
    )


def get_finding(finding_id: str, client=None) -> list[dict]:
    """Every run that found this finding, strongest first.

    A list rather than a row, because the point of a stable id is that two runs
    can agree they found the same thing. One entry is the ordinary case; more
    than one is a table mined twice, and the difference between the entries is
    what a version bump or a parameter sweep did to it.
    """
    from google.cloud import bigquery

    client = client or bigquery.Client()
    statement = f"""
        SELECT {PROVENANCE}
        FROM `{FINDINGS_TABLE}` f
        JOIN `{RUNS_TABLE}` r USING (run)
        WHERE f.finding_id = @finding_id
          AND r.public
        ORDER BY f.jaccard DESC
    """  # noqa: S608 - table names are module constants; the id is bound
    return _rows(
        client, statement, [bigquery.ScalarQueryParameter("finding_id", "STRING", finding_id)]
    )


def list_runs(limit: int = 50, client=None) -> list[dict]:
    """What has been mined, against what, and how it went."""
    from google.cloud import bigquery

    client = client or bigquery.Client()
    statement = f"""
        SELECT r.*, (SELECT COUNT(*) FROM `{FINDINGS_TABLE}` f WHERE f.run = r.run) AS indexed
        FROM `{RUNS_TABLE}` r
        WHERE r.public
        ORDER BY r.findings DESC, r.run
        LIMIT @limit
    """  # noqa: S608 - table names are module constants; the limit is bound
    return _rows(client, statement, [bigquery.ScalarQueryParameter("limit", "INT64", int(limit))])


def get_run(run: str, client=None) -> dict | None:
    """One run's record: the table, the view assignment, the resolved parameters."""
    from google.cloud import bigquery

    client = client or bigquery.Client()
    statement = f"""
        SELECT * FROM `{RUNS_TABLE}` WHERE run = @run AND public
    """  # noqa: S608 - the table name is a module constant; the run is bound
    rows = _rows(client, statement, [bigquery.ScalarQueryParameter("run", "STRING", run)])
    return rows[0] if rows else None


def _rows(client, statement: str, parameters: list) -> list[dict]:
    """Run a bound query and return plain dicts, `resolved_parameters` reopened."""
    from google.cloud import bigquery

    job = client.query(statement, job_config=bigquery.QueryJobConfig(query_parameters=parameters))
    rows = []
    for row in job.result():
        record = dict(row)
        if isinstance(record.get("resolved_parameters"), str):
            record["resolved_parameters"] = json.loads(record["resolved_parameters"])
        rows.append(record)
    return rows


def _integer(value):
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _number(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    dry_run = "--dry-run" in argv
    positional = [a for a in argv if not a.startswith("-")]
    prefix = positional[0] if positional else FINDINGS_PREFIX

    if len(positional) > 1:
        print("usage: pans.index [gs://bucket/prefix/] [--dry-run]", file=sys.stderr)
        return 2

    if not dry_run:
        print(backfill(prefix))
        return 0

    runs = findings = 0
    for run, status, records in collect(prefix):
        row, rows = rows_for(run, status, records)
        runs, findings = runs + 1, findings + len(rows)
        print(f"{row['run']}  {row['outcome'] or 'unrecorded':<10} {len(rows):>5} findings")
    print(f"{runs} runs, {findings} findings (nothing written)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
