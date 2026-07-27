# pans

Find pairs of syntactically different SQL `WHERE` clauses that select nearly the
same rows, and emit them as executable, annotated SQL.

`pans` is the tool; `spile` is the company and the GCP project it deploys into.

A finding looks like this:

```sql
-- redescription #17 | Jaccard 0.81 | support 412/2575
-- LEFT  (attributes: make, color, year)
SELECT id FROM cars WHERE make = 'subaru' AND color = 'black' AND year < 2019;
-- RIGHT (attributes: body_style, crash_rate_decile)
SELECT id FROM cars WHERE crash_rate_decile >= 9 AND body_style = 'sedan';
```

Two descriptions, drawn from disjoint attribute sets, covering almost the same
rows. Neither was specified in advance. The output is valid SQL against the
source schema, so it is directly executable, verifiable, and composable by
downstream tooling.

## Running a job

A job takes a spec naming a table already in the warehouse, how its columns
divide into views, and where findings go. Nothing is uploaded or copied.

```yaml
source: spile-372020.pans.worldbank
destination: gs://spile-pans-findings/worldbank.jsonl
views:
  left:  {prefix: "econ_"}
  right: {prefix: "health_"}
parameters:
  min_support: 0.15
```

```bash
python -m pans.check spec.yaml     # resolve against the schema, seconds, no mining
python -m pans.job spec.yaml       # mine, minutes to hours
python -m pans.report findings.jsonl [--sql]
```

`views: all` puts every mineable column on both sides, with disjointness
enforced per redescription instead of per view. `read_as` names a service
account to impersonate, so a table owned by another organisation is a
permissions question rather than a data-movement one.

## Installing it elsewhere

Other services in the pipeline consume `pans` as a library. It is published to
a private Artifact Registry repository, not to PyPI:

```bash
uv pip install --index-url "https://oauth2accesstoken:$(gcloud auth print-access-token)@us-central1-python.pkg.dev/spile-372020/pans-python/simple/" spile-pans
```

The distribution is `spile-pans` and the import is `pans`. They differ because
`pans` on PyPI is a defensive placeholder owned by someone else, and a build
resolving against both an internal index and PyPI would take theirs as soon as
it outranked ours by version.

## Prior art, and where we sit

This is **redescription mining**, a real field with two decades of work behind
it. Naming it honestly up front, because the alternative is rediscovering it
expensively.

- **Redescription mining** — find pairs of descriptions covering nearly the same
  object set, scored by Jaccard index over their supports, with each description
  drawn from a different *view* (a disjoint subset of attributes). Key work:
  Galbrun & Miettinen (ReReMi, the Siren tool), Mihelčić et al. (CLUS-RM).
  Textbook: Galbrun & Miettinen, *Redescription Mining*, Springer 2017.
- **Subgroup discovery** — the adjacent single-description, target-oriented task.
  Source of the shared vocabulary: *description*, *support*, *extent*,
  *quality measure*.
- **Evolutionary subgroup discovery** — already a mature subfield (NMEEF-SD,
  MESDIF, SDIGA; Carmona, González, del Jesus & Herrera). Evolutionary search
  over rule descriptions is not novel on its own.

Every one of those systems restricts descriptions to Boolean combinations of
attribute-value conditions on existing columns. The motivating example above
already breaks that — *"top 10% of sedans by crash rate"* is a percentile over a
ranked aggregate, i.e. a window function, not a predicate. Standard tools
require it precomputed as a column.

The claim worth defending is therefore about the **description language**, not
the search strategy: *descriptions are a real fragment of SQL — aggregates,
window functions, joins — rather than flat attribute-value conjunctions.* The
counter-claim to keep testing against ourselves: if the useful derived features
can be enumerated in advance as columns, the problem collapses back to standard
redescription mining and we should just run CLUS-RM.

## Decisions

**Views are declared, and disjointness has two forms.** A fixed partition bars
every pair of columns within a side, which forces transitivity: a column
redundant with one group must be assigned to it wholesale, losing its pairings
with the other. Per-pair disjointness — one pool, with the requirement only that
no column appear on both sides of a single redescription — is strictly more
general, and still blocks trivial pairs like `year < 2019` vs `year <= 2018`.
Reproduction uses fixed views because matching a baseline requires matching its
setup.

**No SQL engine in the inner loop.** Atomic predicates are precomputed as
bitmaps over row IDs; evaluating a `WHERE` clause is boolean algebra and Jaccard
is two popcounts. SQL is the *output format*, not the execution substrate.

**Python, not Rust.** At ≤1M rows — and the literature benchmarks are 10³–10⁴ —
an extent is a short bit vector and performance is not the constraint. The
reference implementation, the baselines, and `pysubgroup` are all Python.

**GCP from day one**, with the search loop staying in-memory. BigQuery does
ingest, derived features, and materializes the predicate index; the search runs
single-node against the extract. BigQuery's ~1s query latency would be fatal in
the inner loop and is irrelevant outside it. At benchmark scale this buys no
compute — it is deliberate investment in the service and in the ETL and
governance story.

**Cloud Build for CI**, for the GCP learning and to avoid holding long-lived
credentials in GitHub.

**The LLM layer is a consumer, not part of the service.** It sits outside the
outer surface, reading SQL and statistics and producing prose, caveats and
deduplicated summaries. It is a safety layer rather than a promoter. Critically:
*it is never the enforcement point for anything enforceable mechanically.*
Support thresholds, significance testing, and redundancy-by-extent-overlap live
in the miner, below the LLM, where they cannot be reasoned away. The LLM gets
only what is genuinely judgment.

## Known risks

**Multiple comparisons is the central threat.** 10⁶ descriptions is ~5×10¹¹
pairs; a Bonferroni-style threshold lands near 10⁻¹³. Novelty search is an engine
for maximizing hypotheses tested, which is precisely wrong here. Working in our
favour: for independent subsets of size *m* from *n* rows, expected Jaccard is
≈ *m*/(2*n*−*m*), so high Jaccard between *large-support* sets is genuinely
informative. The danger concentrates in small-support descriptions.

**Small-support findings are quasi-identifiers.** A redescription covering three
rows points at three people. A system that automatically surfaces small-support
subgroups over personal data is an automated re-identification engine that
outputs executable SQL. The minimum-support threshold is therefore a *privacy
control*, not a tuning parameter — the same mechanism the statistics already
demanded.

**LLMs rationalize noise.** Plausible explanation of spurious correlation is
close to their signature failure mode, and this output format hands them
correlations stripped of provenance. LLM triage sits strictly downstream of
significance testing, never in place of it.

**Functional dependencies produce trivial redescriptions, and they dominate.**
`make = 'subaru'` vs `model IN (...)` is attribute-disjoint but vacuous. Measured
on the teeth data without a partition, every one of 447 findings crossed the old
view boundary and the strongest were compositional identities — three trait
columns summing to 1, so one side entails the other by arithmetic. Attribute
disjointness rules out restatements reusing a column; it does nothing about
restatements travelling through a dependency between different columns.

**Syntactic distance is the wrong triviality filter.** Commutativity, equivalent
thresholds on integers, and no-op conjuncts all defeat it. Extent closure and
attribute disjointness are the correct primitives.

## Reproduction

All 384 published teeth redescriptions reproduce exactly at the extent level,
against `python-clired` behind the same `Miner` protocol as the greedy search.
The test is `tests/test_reproduction.py`, gated on `PANS_BENCHMARK_DIR`. Two
upstream defects found in the process are drafted in `contrib/clired/`; until
they land, invoke `python -m blocks.mine.exec_clired` and pass `--result_rep`
*with* a trailing separator. See `docs/reproduction.md` and `benchmarks/`.

## Stack

| Layer | Choice |
|---|---|
| Language | Python 3, `uv` |
| Extents | numpy bool arrays; `pyroaring` only if profiling demands |
| Data | BigQuery, project `spile-372020`, dataset `pans` |
| CI | Cloud Build |
| Infra | `gcloud` in a checked-in idempotent script |
| Baselines | `python-clired` (ReReMi, CLUS-RM), `pysubgroup` |

Extended runs — sweeps, long experiments, benchmarks — live in notebooks, run
against the `notebook` dependency group.

## Where the work is tracked

Status, sequencing and open questions are
[issues](https://github.com/KirbyG/pans/issues), not this file.
