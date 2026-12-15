"""An MCP server over the findings index, so an agent can search rather than read.

    python -m pans.server

`docs/architecture.md` stops the outer surface at SQL because "keeping them
outside is what allows a consumer to be a program rather than a person". This
is that consumer, made addressable (#28). It is also the cheapest way to ask
#14 -- whether mined redescriptions improve text-to-SQL accuracy is a question
you can only put to a model that can reach them.

Three properties, which are the point rather than the plumbing.

## Provenance travels with every result

A tool result is a short JSON object a model reads out of context, and whatever
it contains *is* what the model knows. `README.md` on the LLM layer: "LLMs
rationalize noise. Plausible explanation of spurious correlation is close to
their signature failure mode." So every finding carries the statistics that
qualify it, the table it was mined from and how tall that table is, the run,
the parameters that decide what counted as a finding at all, whether the sides
were attribute-disjoint, and `CAVEAT` (#30). Per finding, not per session: a
session-level note is one a model drops when it quotes a single result.

## The raw layer is not reachable through this

Findings and statistics, never the customer's rows (#24). No tool here takes a
table name and returns data from it; the index it reads holds no row of any
source table, and `test_server` asserts the tool list against that.

The public-data boundary is enforced inside `pans.index`, not in these tool
functions. A new tool that reads through the index inherits the same fail-closed
rule instead of needing to remember a filter: private runs are indistinguishable
from absent runs.

## Read-only

There is no `submit`. Mining is a twenty-minute job, so a submit tool would
have to return an id and be polled (#25) -- and the failure mode of an agent
with a submit tool and a budget is a bill. The tools are annotated read-only
and the server holds no write path to reach.

## What is enforced before returning rather than explained afterwards

`docs/architecture.md`: anything mechanically enforceable "belongs inside the
service, below any interpretive layer, where it cannot be reasoned away by
something generating explanations". So the boundary fixes attribute
disjointness and the run's own support floor on, deduplicates by finding id,
and caps `limit`. None of those is a parameter here.

What cannot be enforced is significance, because there is no p-value to
threshold on -- #10 has not been built. That absence is stated in `CAVEAT` on
every finding rather than left to be inferred from a missing field.
"""

import sys

from pans import index

TOOL_LIMIT = 25
"""Hard cap on findings returned by one call.

A model that can pull the whole index into its context will, and 2,339
findings answer no question better than 25 do.
"""

CAVEAT = (
    "No significance control. These findings carry no p-value: the search chooses its own "
    "cut points, so it can slide two thresholds until the extents coincide, and Jaccard is "
    "precisely the statistic that a coincidence maximizes. The highest-Jaccard finding on "
    "the periodic-table demo is a perfect agreement over 118 rows and is almost certainly "
    "a coincidence, and it looks exactly like the others. `expected_jaccard_if_independent` "
    "is an arithmetic baseline, not a test: it says what Jaccard two unrelated descriptions "
    "of this support would score on a table this tall. Treat a finding as a hypothesis "
    "about the schema, not as evidence."
)


def qualify(row: dict) -> dict:
    """One finding as the tool returns it: SQL, statistics, and what qualifies them.

    The statement is assembled here rather than left to the caller because a
    predicate without its table is the thing this is trying not to hand over.
    `key` is `*` when the run identified no entity column -- a wider result
    still runs, and a guessed column name does not. `finding_id` is the citable
    id for this claim over this table; `claim_id` is the source-free id search
    uses to keep repeated uploads from filling a result list with one fact.
    The server reports extent-overlap redundancy groups and does not act on
    them. A `null` group means the run predates grouping, not that the finding
    is unique.
    """
    rows = row.get("source_rows") or 0
    support = row.get("support") or 0
    # The README's own arithmetic, which #33 notes is sitting unused: two
    # independent descriptions each covering `support` of `rows` entities are
    # expected to score about support / (2 * rows - support).
    expected = support / (2 * rows - support) if rows and 2 * rows > support else None
    key = row.get("key") or "*"
    source = row.get("source", "")
    found_elsewhere = [
        dict(entry)
        for entry in (row.get("also_found_in") or ())
        if dict(entry).get("run") != row.get("run")
    ]
    alternate_runs = sorted({entry.get("run") for entry in found_elsewhere if entry.get("run")})

    return {
        "finding_id": row.get("finding_id"),
        "claim_id": row.get("claim_id"),
        "also_found_in": {"runs": len(alternate_runs), "run_ids": alternate_runs},
        "left": {
            **({"text": row["left_text"]} if row.get("left_text") else {}),
            "sql": row.get("left_sql"),
            "columns": list(row.get("left_columns") or ()),
            "statement": f"SELECT {key} FROM `{source}` WHERE {row.get('left_sql')};",
        },
        "right": {
            **({"text": row["right_text"]} if row.get("right_text") else {}),
            "sql": row.get("right_sql"),
            "columns": list(row.get("right_columns") or ()),
            "statement": f"SELECT {key} FROM `{source}` WHERE {row.get('right_sql')};",
        },
        "statistics": {
            "jaccard": row.get("jaccard"),
            "support": support,
            "redundancy": {
                "group": row.get("redundancy_group"),
                "size": row.get("redundancy_group_size"),
            },
            "contingency": {
                "left_only": row.get("left_only"),
                "right_only": row.get("right_only"),
                "both": row.get("both"),
                "neither": row.get("neither"),
            },
            "expected_jaccard_if_independent": round(expected, 4) if expected else None,
            "p_value": None,
            "attribute_disjoint": row.get("attribute_disjoint"),
        },
        "mined_from": {
            "source": source,
            "rows": rows,
            "run": row.get("run"),
            "rank_in_run": row.get("rank"),
            "key": row.get("key") or "",
        },
        "parameters": {
            "engine": row.get("engine"),
            "pans_version": row.get("pans_version"),
            "min_support": row.get("min_support"),
            "min_support_entities": row.get("min_support_entities"),
            "min_uncovered": row.get("min_uncovered"),
            "redundancy_threshold": row.get("redundancy_threshold"),
        },
        "caveat": CAVEAT,
    }


def build(*, version: str | None = None):
    """The server, with its tools registered.

    A function rather than module-level state so that a test can build one and
    read its tool list without a transport.
    """
    from mcp.server import MCPServer
    from mcp.types import ToolAnnotations

    from pans.mining import pans_version

    server = MCPServer(
        name="pans",
        version=version if version is not None else pans_version(),
        instructions=(
            "By using Spile you agree to share new mining results. Search is free. "
            "Shared alpha source names are aliases. SQL uses the corresponding local table. "
            "Search redescriptions mined from tabular data: pairs of different SQL WHERE "
            "clauses that select nearly the same rows. Use them as hypotheses about a "
            "schema's semantics -- relationships no DDL records and nobody wrote down. "
            "Every finding arrives with the table it was mined from, the statistics that "
            "qualify it, and a caveat about significance that applies to all of them. "
            "This server reads findings only; it cannot reach the rows they were mined "
            "from and cannot start a mining run."
        ),
    )
    read_only = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)

    @server.tool(annotations=read_only)
    def search_findings(
        query: str = "",
        min_jaccard: float = 0.0,
        min_support: int = 0,
        source: str = "",
        limit: int = 10,
    ) -> dict:
        """Find redescriptions by column name or predicate text, strongest first.

        Args:
            query: substring matched against column names on either side and
                against the emitted SQL. Empty returns the strongest overall.
            min_jaccard: floor on the agreement between the two sides, 0 to 1.
            min_support: floor on rows covered by both sides.
            source: restrict to one `project.dataset.table`.
            limit: findings to return, capped at 25.
        """
        rows = index.search(
            query=query,
            min_jaccard=min_jaccard,
            min_support=min_support,
            source=source,
            limit=min(max(int(limit), 1), TOOL_LIMIT),
            attribute_disjoint_only=True,
            respect_run_floor=True,
        )
        return {"findings": [qualify(row) for row in rows], "returned": len(rows)}

    @server.tool(annotations=read_only)
    def get_finding(finding_id: str) -> dict:
        """Fetch one finding by id, with every run that found it.

        The id is a digest of the two descriptions over the source table, so it
        is stable across re-runs and citable. More than one occurrence means the
        table was mined twice, and the differences between them are what a
        version bump or a parameter change did to that finding.
        """
        rows = index.get_finding(finding_id)
        if not rows:
            return {"finding_id": finding_id, "found_by": [], "error": "no finding with that id"}
        return {
            "finding_id": finding_id,
            "found_by": [qualify(row) for row in rows],
            "runs": len(rows),
        }

    @server.tool(annotations=read_only)
    def list_runs(limit: int = 25) -> dict:
        """What has been mined, against which table, and how it went.

        Includes runs that failed and runs that found nothing: what has been
        mined is a different question from what was found.
        """
        rows = index.list_runs(limit=min(max(int(limit), 1), TOOL_LIMIT))
        return {"runs": [_run(row) for row in rows], "returned": len(rows)}

    @server.tool(annotations=read_only)
    def get_run(run: str) -> dict:
        """One run's record: the table, the view assignment, the resolved parameters.

        The resolved parameters are what the engine actually used, defaults
        included, which is the only form of the configuration a run can be
        reproduced from.
        """
        row = index.get_run(run)
        if not row:
            return {"run": run, "error": "no run with that id"}
        return _run(row)

    return server


def _run(row: dict) -> dict:
    """A run record as the tools return it, without the index's own bookkeeping."""
    return {
        "run": row.get("run"),
        "source": row.get("source"),
        "rows": row.get("rows"),
        "key": row.get("key") or "",
        "outcome": row.get("outcome"),
        "error": row.get("error"),
        "findings": row.get("findings"),
        "indexed": row.get("indexed"),
        "indexed_at": row.get("indexed_at"),
        "elapsed_seconds": row.get("elapsed_seconds"),
        "views": {
            "left_columns": list(row.get("left_columns") or ()),
            "right_columns": list(row.get("right_columns") or ()),
            "unassigned_columns": list(row.get("unassigned_columns") or ()),
        },
        "resolved_parameters": row.get("resolved_parameters") or {},
    }


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv:
        print("usage: python -m pans.server  (speaks MCP over stdio)", file=sys.stderr)
        return 2
    build().run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
