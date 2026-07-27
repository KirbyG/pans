# pans

Find pairs of syntactically different SQL `WHERE` clauses that select nearly the
same rows, and emit them as executable, annotated SQL.

`pans` is the tool; `spile` is the company and the GCP project it deploys into.

A finding looks like this:

```sql
-- redescription #17 | Jaccard 0.81 | support 412/2575 | p_adj < 1e-6
-- LEFT  (attributes: make, color, year)
SELECT id FROM cars WHERE make = 'subaru' AND color = 'black' AND year < 2019;
-- RIGHT (attributes: body_style, crash_rate_decile)
SELECT id FROM cars WHERE crash_rate_decile >= 9 AND body_style = 'sedan';
```

Two descriptions, drawn from disjoint attribute sets, covering almost the same
rows. Neither was specified in advance. The output is valid SQL against the
source schema, so it is directly executable, verifiable, and composable by
downstream tooling.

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

**Where we are actually differentiated:** every one of those systems restricts
descriptions to Boolean combinations of attribute-value conditions on existing
columns. The motivating example above already breaks that — *"top 10% of sedans
by crash rate"* is a percentile over a ranked aggregate, i.e. a window function,
not a predicate. Standard tools require it precomputed as a column.

The claim worth defending is therefore about the **description language**, not
the search strategy: *descriptions are a real fragment of SQL — aggregates,
window functions, joins — rather than flat attribute-value conjunctions.*

The counter-claim to keep testing against ourselves: if the useful derived
features can be enumerated in advance as columns, the problem collapses back to
standard redescription mining and we should just run CLUS-RM.

## Roadmap

### Milestone 1 — reproduce Galbrun & Miettinen

Match published redescriptions exactly. No novelty attempted. This establishes
`clired` as a correctness oracle, not merely a baseline, and pins down the
extent machinery everything else sits on.

### Milestone 2 — ship a SQL-emitting redescription miner on GCP

Wrap a miner behind a stable interface and run it as a cloud service that emits
findings as executable SQL against the customer's own schema.

**The view partition is an input, not a limitation to remove.** A customer knows
which of their columns come from which system, and saying so is a reasonable
onboarding question. Supplied, the miner produces findings that separate by
instrument every time; unsupplied, no mechanism tried has produced them at all.
See `docs/unpartitioned.md`.

The engine is our own greedy search. `clired` remains behind the same `Miner`
protocol as baseline and correctness oracle.

### Milestone 3 — richer descriptions, and mining without a supplied partition

Grow the description language past what flat attribute-value conditions can
express — derived columns, aggregates, window functions, joins. And recover the
partition rather than being told it, which four mechanisms have now failed to
do and which the published methods do not attempt.

This is where the defensible research claim lives, and it runs in parallel with
client work rather than ahead of it. Progress so far is on the
`spike/coevolution` branch and in `docs/unpartitioned.md`.

## Immediate goal

Validate the milestone 2 backend by wrapping `clired` into a cloud service with
the correct **inner and outer surface**.

The **inner surface** is the boundary between our code and the search engine.
Getting it right means milestone 3 swaps the engine without touching anything
above it: a miner takes prepared views and parameters, and returns
redescriptions with their extents. `clired` sits behind that boundary as a
subprocess; a future engine sits behind it in-process.

The **outer surface** is what a client sees: schema in, view assignment,
findings out as executable SQL with the statistics that qualify them — Jaccard,
support, the contingency table, a p-value. No prose, no caveats, no ranking by
interestingness. Those are a consumer's job, and keeping them out is what lets
the service be consumed by something other than a person.

Wrapping an engine we have already validated to exact agreement means surface
defects are unambiguous — a wrong result is a wrapper defect, since the engine's
answers are known.

## Decisions

**Fixed views while reproducing, per-pair disjointness thereafter.**
Arbitrary column partitions do *not* preserve expressibility. An approximate
equivalence whose two natural descriptions both fall inside one view is
structurally undiscoverable — and the motivating example above dies under the
obvious partition of a cars table (`body_style` groups naturally with
`make`/`color`/`year`, not with `crash_rate`). The literature's escape hatch is
to gather all attributes into one dataset and require only that no attribute
appear in both queries of a pair. That is strictly more general than any fixed
partition and still blocks trivial pairs like `year < 2019` vs `year <= 2018`.
Reproduction keeps fixed views anyway, because matching the baseline requires
matching its setup.

**No SQL engine in the inner loop.** Atomic predicates are precomputed as
bitmaps over row IDs; evaluating a `WHERE` clause is boolean algebra and Jaccard
is two popcounts. SQL is the *output format*, not the execution substrate.

**Python, not Rust.** At ≤1M rows — and the literature benchmarks are 10³–10⁴ —
an extent is a short bit vector and performance is a non-issue. The reference
implementation, the baselines, and `pysubgroup` are all Python. Revisit when the
the description language enlarges the search space; PyO3 makes porting a hot loop
incremental at that point.

**GCP from day one**, with the search loop staying in-memory. BigQuery does
ingest, derived features, and materializes the predicate index; the evolutionary
loop runs single-node against the extract. BigQuery's ~1s query latency would be
fatal in the inner loop and is irrelevant outside it. At benchmark scale this
buys no compute — it is deliberate investment in the service and in the ETL and
governance story.

**Cloud Build for CI**, for the GCP learning and to avoid holding long-lived
credentials in GitHub.

**The LLM layer is a consumer, not part of the service.** It sits outside the
outer surface, reading SQL and statistics and producing prose, caveats and
deduplicated summaries. It is a safety layer rather than a promoter — it cleans
up, translates, removes redundant findings, and attaches
correlation-vs-causation caveats. Critically: *it is never the enforcement point for anything enforceable
mechanically.* Support thresholds, significance testing, and
redundancy-by-extent-overlap live in the miner, below the LLM, where they cannot
be reasoned away. The LLM gets only what is genuinely judgment.

## Known risks

**Multiple comparisons is the central threat.** 10⁶ descriptions is ~5×10¹¹
pairs; a Bonferroni-style threshold lands near 10⁻¹³. Novelty search is an engine
for maximizing hypotheses tested, which is precisely wrong here. Mitigation is
Westfall–Young permutation testing, adopted deliberately rather than bolted on.
Working in our favour: for independent subsets of size *m* from *n* rows,
expected Jaccard is ≈ *m*/(2*n*−*m*), so high Jaccard between *large-support*
sets is genuinely informative. The danger concentrates in small-support
descriptions.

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
Approximate-FD profiling is therefore a requirement rather than a refinement.

**Syntactic distance is the wrong triviality filter.** Commutativity, equivalent
thresholds on integers, and no-op conjuncts all defeat it. Extent closure and
attribute disjointness are the correct primitives.

## Downstream

Text-to-SQL RAG systems (e.g. [Vanna](https://github.com/vanna-ai)) train on DDL,
documentation, and SQL query logs. Our output is exactly that shape: validated
SQL encoding semantic facts about a schema that no DDL captures and no human
wrote down. The hypothesis worth testing is whether injecting mined
redescriptions into such a corpus measurably improves downstream text-to-SQL
accuracy — which would convert *"is this finding interesting?"* (subjective, the
weak point of any pattern-mining evaluation) into a benchmark.

## Stack

| Layer | Choice |
|---|---|
| Language | Python 3, `uv` |
| Extents | numpy bool arrays; `pyroaring` only if profiling demands |
| Data | BigQuery, project `spile-372020`, dataset `pans` |
| CI | Cloud Build |
| Infra | `gcloud` in a checked-in idempotent script; Terraform when it earns its keep |
| Baselines | `python-clired` (ReReMi, CLUS-RM), `pysubgroup` |

## Status

**Milestone 1.**

- [x] `python-clired` verified; two upstream defects found and drafted — see
      `contrib/clired/`. Until they land, invoke
      `python -m blocks.mine.exec_clired` and pass `--result_rep` *with* a
      trailing separator.
- [x] Benchmarks sourced — three obtainable, three not, see `benchmarks/`.
- [x] Teeth views in BigQuery: `pans.teeth_traits` and `pans.teeth_bio`,
      28,886 sites joining 1:1 on `ID`.
- [x] **All 384 published teeth redescriptions reproduce exactly** at the extent
      level — `tests/test_reproduction.py`, gated on `PANS_BENCHMARK_DIR`.
- [x] **End-to-end gap explained.** The best redescription reproduces exactly
      (0.681); the count gap is `max_inits`, a default `preferences.xml` never
      sets. 100 → 92 findings, 200 → 188, extrapolating to ~400 for the
      published 384. See `benchmarks/`.

**Toward the immediate goal.**

- [ ] `Redescription` type carrying descriptions, extents and contingency.
- [ ] Miner interface, with `clired` behind it as the first implementation.
- [ ] SQL emitter for a full redescription.
- [ ] Per-pair attribute disjointness in place of fixed views.
- [x] Deployment path: image in Artifact Registry, `pans-mine` Cloud Run Job
      in `us-central1`, executed end to end.
- [x] Job reads BigQuery and writes findings to a bucket or a table.
- [x] Parameter sweeps as parallel Cloud Run tasks.
- [ ] Public interface: how a customer names a table, declares views, and
      collects findings.

## Proposals

Statistical error control is designed but deliberately off the roadmap, tracked
as issues rather than plans:

- [#1](https://github.com/KirbyG/pans/issues/1) — FDR via Benjamini–Hochberg.
  Cheap; controls FDR over reported findings, but does not correct for the size
  of the search.
- [#2](https://github.com/KirbyG/pans/issues/2) — FWER via Westfall–Young with
  Tarone pruning. Corrects for the search itself; costs P+1 mining runs.
