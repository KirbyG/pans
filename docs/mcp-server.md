# Findings as a searchable surface

Findings leave a run as JSONL in a bucket, one object per run. That is the
artifact a customer is handed and the thing the reproduction tests read. It is
not something a program can search: answering "which runs found something above
Jaccard 0.9 on a column called `Density`" against it means listing every prefix,
downloading every object, and parsing all of them.

Two pieces sit on top of it. `pans.index` copies the findings into BigQuery.
`pans.server` serves them over MCP, so a consumer can be a program rather than
a person — which is the reason `docs/architecture.md` stops the outer surface
at SQL in the first place.

## The index

Two tables in `spile-372020.results`, both derived and both rebuildable from
the bucket:

| table | one row per | carries |
|---|---|---|
| `runs` | mining run | the source table and its height, the view assignment, the outcome, and the resolved parameters |
| `findings` | finding, per run | the two SQL predicates, their columns, the contingency table, and the finding's id |

A run is the entity that has parameters, so `resolved_parameters` is a column
of `runs` rather than a mapping repeated on every finding. The parameters that
decide what counted as a finding at all — `min_support`, `min_support_entities`,
`min_uncovered`, `max_support_entities`, `engine`, `pans_version` — are lifted
into typed columns beside it, and the whole mapping is kept as JSON so the
lifting loses nothing.

`runs` carries the runs that produced nothing, including the ones that failed.
What has been mined is a different question from what was found. `indexed_at`
is set when a finished run is appended to the derived index, and is `null` for
bucket artifacts that did not record an index write.

Both tables hold findings and statistics. Neither holds a row of any source
table: the index is the reports layer described in `README.md`, and indexing
findings does not license indexing the rows behind them. The column lists are
asserted in `tests/test_index.py` rather than described here, because adding a
column is the moment that could stop being true.

The index may hold every run, public or private. Serving is narrower: a run is
private unless it is positively known to be public, either by `public: true` in
the run status or by an exact source-table allowlist in `pans.index`. The server
serves only public runs and findings from public runs. A private run is reported
exactly like a missing run: `get_run` returns no row for either, and findings
that exist only in private runs are not searchable or fetchable.

When findings are copied into the derived index, their `left_sql` and
`right_sql` clauses are parsed and re-rendered with quoted identifiers. The
JSONL in the bucket is the original artifact and is not changed. Measured on
2026-07-31, 68 of 2,339 indexed findings had clauses that BigQuery rejected
because `Group` or `Natural` appeared as bare reserved-word identifiers,
including 5 of the strongest 25 findings.

Rebuild the whole index from the bucket:

```bash
python -m pans.index
```

Inspect what a rebuild would load, without writing:

```bash
python -m pans.index --dry-run
```

## A finding's identity

`rank` orders one run under one set of parameters. Move `min_support` a
hundredth and rank 17 is a different finding wearing the same number, so
`rank` cannot be cited, fetched, or compared across runs.

`pans.identity` names a finding by a digest of its two descriptions over the
source table. The digest is taken from a canonical form that equates
commutativity, associativity, side order, a repeated conjunct, and two bounds
on one column under `AND`. It does not equate thresholds that happen to select
the same rows, a union of intervals under `OR`, findings over different tables,
or a finding whose column was renamed. `normal_form` returns the exact string
the digest is taken from, so two ids that disagree can be made to say why.

The id can be computed from the structured descriptions a run holds, or read
back out of written SQL by `finding_id_from_sql`. The second route is what lets
findings already in the bucket be indexed without re-mining them, and
`tests/test_identity.py` asserts the two routes agree.

## Redundancy by extent

Each current finding records a `redundancy_group`: the `finding_id` of the
highest-ranked finding in the same single-linkage extent-overlap group. The
overlap is Jaccard over the rows both descriptions cover, `(left_extent &
right_extent) / (left_extent | right_extent)`, at the run's recorded
`redundancy_threshold`. `redundancy_group_size` is the number of findings in
that group.

The server reports this grouping and does not collapse or filter on it. A
`null` group means the run predates this field, not that the finding is unique.

## The server

```bash
python -m pans.server
```

Speaks MCP over stdio. To reach it from a client, point the client at the
interpreter that has the package installed:

```json
{
  "mcpServers": {
    "pans": {
      "command": "/Users/kirbygordon/Code/spile/pans/.venv/bin/python",
      "args": ["-m", "pans.server"]
    }
  }
}
```

Four tools, all read-only:

| tool | returns |
|---|---|
| `search_findings` | findings matching a column name or predicate substring, strongest first |
| `get_finding` | one finding by id, with every run that found it |
| `list_runs` | what has been mined, against what, and how it went |
| `get_run` | one run's table, view assignment, and resolved parameters |

There is no `submit`. Mining is a twenty-minute job, so a submit tool would
have to return an id and be polled, and the failure mode of an agent with a
submit tool and a budget is a bill.

### Every result carries its provenance

A tool result is a short JSON object a model reads out of context, and whatever
it contains is what the model knows. `README.md` names the failure mode: LLMs
rationalize noise, and plausible explanation of spurious correlation is close
to their signature error. So each finding arrives with the statistics that
qualify it, the table it was mined from and that table's height, the run and
the rank within it, the parameters that decided what counted, whether the sides
were attribute-disjoint, the extent-overlap redundancy group, and a caveat.

The caveat is attached per finding rather than per session, because a
session-level note is one a model drops when it quotes a single result.

`statistics.p_value` is `null` and the caveat says why: there is no
significance control, so no finding this system emits can be described as
significant. `statistics.expected_jaccard_if_independent` is the README's own
arithmetic — two independent descriptions each covering *m* of *n* rows are
expected to score about *m*/(2*n*−*m*) — and it is a baseline rather than a
test. On the periodic-table demo's top finding it reads 0.2165 against an
observed 1.0, and that finding is still a coincidence.

### What the boundary enforces rather than explains

`docs/architecture.md`: anything mechanically enforceable belongs inside the
service, below any interpretive layer, "where it cannot be reasoned away by
something generating explanations". At this boundary that means four things,
none of them a tool argument:

- **Attribute disjointness.** Pairs whose sides share a column can be
  restatements rather than findings, and are not returned.
- **The run's own support floor.** A finding below the floor its run resolved
  is not returned.
- **Deduplication by finding id.** A redescription is symmetric and
  `GreedyMiner` emits both orderings, so a third of some runs' findings are the
  mirror of another. Returning both tells a model the same thing twice and
  lets it read that as corroboration.
- **A cap on `limit`.** A model that can pull the whole index into its context
  will.

### What it cannot reach

No tool accepts a table to read, a query to run, or a column to fetch values
from. The server reads the index, the index holds no row of any source table,
and `tests/test_server.py` asserts the tool surface against that.
