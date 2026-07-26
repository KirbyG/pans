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

### Milestone 1 — reproduce

Match published results with existing tools, then match them with our own
implementation. No novelty attempted.

1. **Verify the baseline runs.** `pip install python-clired` (the CLI companion
   to Siren, carrying ReReMi and the tree-based miners), run it on a shipped
   dataset, reproduce a published number. *This gates everything downstream and
   needs no infrastructure.*
2. Pin benchmark datasets and their view partitions. The climate/species data
   from the Galbrun & Miettinen line is canonical.
3. Build our own layer: discretization → atomic predicates → extents → Jaccard.
4. **Validate against clired on identical input.** clired is not only a baseline,
   it is a *correctness oracle* — any miner we write should recover the
   redescriptions it finds.
5. SQL emitter, in the format shown above.
6. Statistical significance gate (Westfall–Young permutation testing).

### Milestone 2 — extend

1. **Drop the fixed view partition.** Replace global views with *per-pair
   attribute disjointness* (see Decisions below).
2. Grow the description language toward real SQL: derived columns, aggregates,
   window functions, then joins.
3. Evolutionary / novelty search over the enlarged description space.
4. LLM presentation layer (see Decisions).

## Decisions

**Fixed views for milestone 1, per-pair disjointness for milestone 2.**
Arbitrary column partitions do *not* preserve expressibility. An approximate
equivalence whose two natural descriptions both fall inside one view is
structurally undiscoverable — and the motivating example above dies under the
obvious partition of a cars table (`body_style` groups naturally with
`make`/`color`/`year`, not with `crash_rate`). The literature's escape hatch is
to gather all attributes into one dataset and require only that no attribute
appear in both queries of a pair. That is strictly more general than any fixed
partition and still blocks trivial pairs like `year < 2019` vs `year <= 2018`.
Milestone 1 keeps fixed views anyway, because matching the baseline requires
matching its setup.

**No SQL engine in the inner loop.** Atomic predicates are precomputed as
bitmaps over row IDs; evaluating a `WHERE` clause is boolean algebra and Jaccard
is two popcounts. SQL is the *output format*, not the execution substrate.

**Python, not Rust.** At ≤1M rows — and the literature benchmarks are 10³–10⁴ —
an extent is a short bit vector and performance is a non-issue. The reference
implementation, the baselines, and `pysubgroup` are all Python. Revisit when the
milestone-2 grammar enlarges the search space; PyO3 makes porting a hot loop
incremental at that point.

**GCP from day one**, with the search loop staying in-memory. BigQuery does
ingest, derived features, and materializes the predicate index; the evolutionary
loop runs single-node against the extract. BigQuery's ~1s query latency would be
fatal in the inner loop and is irrelevant outside it. At benchmark scale this
buys no compute — it is deliberate investment in milestone 2 and in the ETL and
governance story.

**Cloud Build for CI**, for the GCP learning and to avoid holding long-lived
credentials in GitHub.

**The LLM layer is a safety layer, not a promoter.** It cleans up, translates to
prose, removes redundant findings, and attaches correlation-vs-causation
caveats. Critically: *it is never the enforcement point for anything enforceable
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

**Functional dependencies produce trivial redescriptions.** `make = 'subaru'` vs
`model IN (...)` is attribute-disjoint but vacuous. Needs approximate-FD
profiling to discount. Known, deferred.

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

- [x] **Baseline verified.** `python-clired` 6.0.8 installs clean (10 deps, no
      GUI) and recovers a planted redescription exactly. Two upstream defects
      found and fixed/reported — see `contrib/clired/`. Until they land, invoke
      `python -m blocks.mine.exec_clired` and pass `--result_rep` *with* a
      trailing separator.
- [x] **Benchmarks sourced.** Three obtainable, three not — see `benchmarks/`.
      Bio small runs but does not match published numbers on default
      parameters; the teeth dataset ships its parameters, so lead with that.
- [x] Python scaffold, Cloud Build CI, GCP project and budget alert
- [x] **Teeth data in BigQuery.** `pans.teeth_traits` and `pans.teeth_bio`,
      28,886 sites, joining 1:1 on `ID`.
- [ ] Extents: discretize the enabled columns in SQL, pull the extent matrix
- [ ] Reproduce the 384 published teeth redescriptions
