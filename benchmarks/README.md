# Benchmark datasets

Where the published redescription mining data actually lives, what shape it is,
and how far we got reproducing published numbers. Data files are gitignored;
this is the provenance record.

## Available

### Teeth / ecometrics — the strongest reproduction target

<https://github.com/zliobaite/teeth-redescription> — Galbrun, Tang, Fortelius &
Žliobaitė, *Palaeontologia Electronica* 2018, doi:10.26879/786.

Already in clired CSV, and **the only source shipping data, parameters, and
expected output together**:

| file | contents |
|---|---|
| `IUCN_all-splits_nbspc3+_agg_rounded3.csv` | LHS, 28,886 sites × 12 dental traits |
| `IUCN_all_nbspc3+_bio.csv` | RHS, 28,886 sites × 19 WorldClim vars + long/lat |
| `preferences.xml` | the exact published run |
| `biotraits_i.01o.6_rounded3.queries` | **384 published redescriptions**, Jaccard 0.027–0.681 |

Published parameters: `min_itm_in 0.01`, `min_itm_out 0.6`, `max_var_s0 4`,
`max_var_s1 2`, `neg_query Positive`.

Loaded into BigQuery as `pans.teeth_traits` and `pans.teeth_bio`; they join 1:1
on `ID` across 28,886 sites. Note **28,886, not 28,887** — both files are 28,888
lines, and the second is the `enabled_col` mask rather than data.

Start here. Having the parameters is worth more than having a smaller dataset.

### Bio small — the canonical niche-finding data

Not on any Siren page. Ships inside the ReReMi 1.0 code archive:
<https://members.loria.fr/EGalbrun/resources/GM11_black_code.tar.gz> → `ReReMi_1.0/bio/`

1271 entities (~50 km grid squares, Northern Europe, 50–71°N). LHS 119 mammal
species, Boolean, density 0.2596. RHS 24 numerical variables — 12 monthly mean
temperatures (**tenths of °C**) and 12 monthly precipitation (mm).

Native format is legacy ReReMi, not CSV: `.datbool` is 1-based
`entity⇥var⇥value` triples with an `nb_ent nb_var 0` header; `.densenum` is one
row per *variable*, 1271 values each. Needs conversion.

Conversion was checked two ways: computed density 0.2596 against the paper's
0.259, and climate values against the Siren toy file for shared entities
(`26WPS1`: `mean_temp_1 = 1`, `prec_1 = 116.5`).

**No config file ships with it**, so the parameters behind the published numbers
are undocumented.

### Siren toy data

<https://cs.uef.fi/siren/data/toys/> — `data_LHS.csv` (278 entities × 9 species,
`type=B`), `data_RHS.csv` (278 × 10 climate + `id,long,lat`, `type=N`).
Officially "a very small variant of the data used in biological niche finding."
Also `ecoEu_*` (1968 entities), `stocks_timed_var.csv`, `vaalikone.siren`.

## Not available — checked, and negative

- **Full Bio** (2575 entities × 194 mammals / × 48 climate), the version in the
  GM12 tables and on the Siren use-cases page. `cs.uef.fi/siren/data/` lists only
  `toys/` and `vaalikone/`; `cs.helsinki.fi/u/galbrun/redescriptors/` returns
  **403**; `siren.gforge.inria.fr` is **dead**; the GitLab repo has no `data/`.
  Would need rebuilding from the European Mammal Atlas + WorldClim, or an email.
- **DBLP** (GM12: 2345×2345, density 0.005). Paper says it matches Gallo et al.;
  not shipped in any archive on the resources page.
- **CLUS-RM benchmark data.** `github.com/matmih/CLUS-RM-library` is Java only,
  no datasets. arXiv 2006.12227 links none.

Note: `members.loria.fr/EGalbrun/` now redirects to an empty page at
`cs.uef.fi/~estheg/`, but `members.loria.fr/EGalbrun/resources/` is still live
and holds the archives.

## clired CSV format

Rows are entities, columns are variables, one file per side, same entity set.

- **Type annotation** appended to the header line: `...,varN # type=B`. Parsed by
  `csv_reader.py` via `#*\s*"?type=(?P<type>\w)"?`. `B`/`N`/`C` force *all*
  variables to Boolean/numerical/categorical. Optional, but `type=N` matters for
  numeric columns holding only two distinct values, which would otherwise infer
  as Boolean.
- **ID column** optional. Recognized: `id, identifier, ID, IDS, ids, Id`;
  coordinates `long/longitude`, `lat/latitude`; time `cond_var, timeid`.
- **Entity matching across sides**: by id, else by coordinates, else by row
  order — in which case row counts must match exactly or it errors.
- **NA string** defaults to `nan`, overridable via `NA_str`.
- **Delimiter** `delim_in`, default auto.
- **Special rows**: first cell `enabled_col`/`enabled_cols` carries `T`/`F` per
  column to disable variables. Also `enabled_row(s)`, `groups_col(s)`. Rows
  matching `^\s*#` are comments.

## Reproduction status

Ran clired 6.0.8 on Bio small with **default parameters**, 2m38s:

| | published (GM11 Table 4) | ours, defaults |
|---|---|---|
| best Jaccard | 0.948 (support 931) | **0.904** (support 1091) |
| 2nd | 0.947 (931) | 0.897 (1070) |
| 3rd | 0.934 (911) | 0.892 (1061) |
| 4th | 0.926 (888) | 0.885 (1058) |
| 5th | 0.924 (823) | 0.884 (305) |
| count | — | 39 |

All p-values 0.000, and the structure is ecologically plausible — species
presence against monthly temperature and precipitation ranges.

**Not a match.** Consistently ~0.04 low with noticeably larger supports, which
is the signature of a looser support constraint rather than a broken conversion.
Candidate causes, in order of suspicion:

1. Default parameters differ from the published run — no config ships with Bio.
2. clired 6.0.8 differs from ReReMi 1.0, which is what produced the table.
3. The conversion is subtly wrong, though two independent checks say otherwise.

The teeth dataset resolves this ambiguity: it ships `preferences.xml`, so a
mismatch there is a real mismatch rather than a parameter guess. Do that next.

## Teeth, end to end

Running clired 6.0.8 on the teeth views with the shipped `preferences.xml`
takes **19m55s** and returns 92 redescriptions against the published 384.

| | published | ours |
|---|---|---|
| count | 384 | 92 |
| best | 0.680698 | 0.681 |
| next four | 0.6676, 0.6545, 0.6315, 0.6293 | 0.631, 0.629, 0.620, 0.619 |
| median | 0.360 | 0.470 |
| minimum | 0.027 | 0.265 |

The best redescription agrees exactly and our fourth and fifth appear in the
published top five, so scoring, variable alignment and comparison semantics are
correct — as the extent-level check already established independently. What
differs is how much of the weak tail is retained: the published set keeps
redescriptions down to 0.027, ours floor at 0.265.

The output schemas also differ between versions. This run emits
`rid, query_LHS, query_RHS, acc, pval, card_Exo, card_Eox, card_Exx, card_Eoo`;
the published file has `query_LHS, query_RHS, acc, pval, card_alpha, card_beta,
card_gamma, card_delta`. Column position is not portable across versions and
should be resolved by header name.

### The gap is `max_inits`

The run log scans all 209 variable pairs for initial candidates, then stops
expanding at exactly 100 — the default for `max_inits`, which
`preferences.xml` never sets. Doubling it confirms the relationship is linear:

| `max_inits` | redescriptions | score floor |
|---|---|---|
| 100 (default) | 92 | 0.265 |
| 200 | 188 | 0.135 |
| published | 384 | 0.027 |

Both count and floor extrapolate cleanly, putting the published run near
`max_inits = 400`. A redundancy filter was ruled out first: our set is *more*
internally redundant (5.2% of pairs above 0.5 row overlap) than the published
one (1.0%), so `max_overlap_rows` cannot be what removed the tail.

This is the case for recording resolved rather than supplied parameters. The
published parameter file is complete and correct, and reproducing from it gives
a quarter of the results, because the decisive value is a default that changed.

The 19m55s figure is what makes permutation-based correction expensive: a
thousand permutations run serially is roughly two weeks.

## Teeth without a fixed partition

Our own engine over all 30 mineable columns, once with the published partition
and once with every column available to either side, `min_support 0.01`,
`min_uncovered 0.6`, `max_var` 4 and 2.

| | findings | best Jaccard | runtime |
|---|---|---|---|
| clired, published partition | 92 | 0.681 | 19m55s |
| ours, published partition | 73 | **0.849** | 4s |
| ours, no partition | 447 | 1.000 | 32s |

Two results, one whose cause is not what it looked like and one disqualifying.

### The partitioned comparison is not explained by finer cut points

The better best score is not the cut points. Restricting our own engine to a
fixed grid of bucket boundaries, with seeding, growth, admissibility and
parameters untouched, leaves it above clired at every grid size measured:

| cut points | findings | best Jaccard | findings >= 0.5 | runtime |
|---|---|---|---|---|
| 4 buckets | 24 | 0.8197 | 18 | 1.6s |
| 8 | 35 | 0.7966 | 29 | 1.9s |
| 16 | 53 | **0.8531** | 40 | 2.3s |
| 32 | 65 | 0.8479 | 46 | 2.7s |
| 64 | 74 | 0.8479 | 52 | 3.1s |
| every distinct value | 73 | 0.8489 | 52 | 3.6s |

Four buckets is coarser than clired would run and already scores 0.8197 against
its 0.681, so the gap has another cause. Peak Jaccard saturates by 16 buckets and
searching every distinct value does not beat it.

What resolution buys is coverage: three times the findings, and 52 against 18
scoring at least 0.5, for 2.2x the runtime. Growth off and paired over all 209
trait-bio column pairs, full resolution wins the majority of pairs at every grid
size, by +0.054 mean Jaccard against 4 buckets and +0.006 against 16 or more.

Those extra findings hold up. Mined on a random half of the sites and scored on
the other half, median held-out Jaccard matches median mined Jaccard to within
0.01 at every resolution, in either direction, and no finding above 0.5
collapsed. Generalization tracks support rather than resolution — pooling every
finding from a run with the floor dropped to 20 sites:

| support | mean drop held out |
|---|---|
| 20–500 | +0.035 |
| 500–1,000 | +0.017 |
| 1,000–2,500 | +0.003 |
| 2,500+ | −0.007 |

At `min_support 0.01` every finding on this table rests on at least 288 sites,
which is the range where the drop has already gone flat. The `min_support` floor
adopted as a statistical control and defended as a privacy control is also what
makes fine cut points free.

Measured in `notebooks/cut-resolution.ipynb`, on the 30 teeth columns, whose
median cardinality is 313. The 16-bucket saturation point is a property of those
columns and does not transfer to continuous measurements unmeasured.

### Per-pair disjointness is not a sufficient triviality filter

Every one of the 447 no-partition findings crosses the old view boundary, and
the strongest are algebra rather than ecology:

```sql
-- jaccard 1.0000 | support 492
SELECT ID FROM teeth WHERE MEAN_FCT_HOD:1 <= 0.867 AND MEAN_FCT_HOD:2 <= 0.0;
SELECT ID FROM teeth WHERE MEAN_FCT_HOD:3 >= 0.133;
```

`MEAN_HYP:1..3` and `MEAN_FCT_HOD:1..3` are compositional — each triple sums to
1.000 across 100% of rows. So `HOD:2 = 0` and `HOD:1 <= 0.867` *entail*
`HOD:3 >= 0.133`, exactly. The two sides share no column and the finding is
still vacuous.

Attribute disjointness rules out restatements that reuse a column. It does
nothing about restatements travelling through a functional dependency between
different columns.

How much of the output that accounts for, classified against the algebraic
relations actually present — the two compositional trait triples, and the exact
WorldClim identity `bio7 = bio5 - bio6`:

| class | n | max | median |
|---|---|---|---|
| algebraic, within a dependent group | **3** | 1.0000 | 0.8017 |
| trait vs trait | 46 | 0.9787 | 0.8392 |
| bio vs bio | 123 | 0.9652 | 0.8620 |
| trait vs bio, cross-domain | 275 | 0.9610 | 0.8013 |

So the arithmetic is a small minority, not the bulk. What it does is take the
top: the single provably algebraic finding is rank 1 at Jaccard 1.0000, and the
next finding scores 0.9787. There is a clean break, but it sits at exactly 1.0
because these compositions are exact — an approximate dependency would land
inside the distribution and leave no gap to cut at.

The first cross-domain finding, the kind the science is actually about, is rank
12 of 447 at 0.9610, and cross-domain findings are the majority of the output.

The genuinely ambiguous group is neither of those: 169 within-domain findings
that are not explained by any dependency we detected. They may be real
correlations between related measurements, or dependencies we have not found.
Distinguishing them is what approximate-FD profiling is for.

### The superset invariant does not hold

Zero of the 73 partitioned findings reappear in the no-partition run.

The reasoning that predicted otherwise — every fixed-partition redescription
satisfies per-pair disjointness, so dropping the partition can only add — is
true of the *hypothesis space* and false of *what a greedy search returns*. A
greedy search follows gradients, and with dependency artifacts sitting at
Jaccard 1.0 it climbs those instead. Reachability is not recovery.

An exhaustive search would satisfy the invariant. No search we would actually
run does.
