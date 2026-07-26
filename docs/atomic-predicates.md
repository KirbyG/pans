# Atomic predicates

How a table becomes a search space, and why the obvious approach — bin every
numeric column and materialize a bitmap per bin — is both slower and less
expressive than it needs to be.

## The unit

An **atomic predicate** is the smallest condition a description can contain:
a single test against a single column.

```sql
MEAN_HYP_1 > 0.646
bio1_TMeanY BETWEEN 4.2 AND 18.7
folds_split_C = 'F:EU'
```

Descriptions are Boolean combinations of these. Redescription mining searches
over those combinations, so the atomic predicates fix the vocabulary — anything
not expressible as a combination of them is outside the hypothesis space
entirely, no matter how good the search is.

## Extents are the only thing that matters

Every predicate is evaluated exactly once, against every row, producing a
**extent**: a Boolean mask of length *n*, one bit per entity. After that the
data is irrelevant. Jaccard, support, conjunction, disjunction and negation are
all set algebra on masks.

```
MEAN_HYP_1 > 0.646   →   [0,1,1,0,1,0,0,1, ...]   28,886 bits
```

This is the whole reason the inner loop never touches SQL. SQL is how findings
are *reported*; masks are how they are *computed*.

Two predicates with the same extent are the same predicate as far as the search
is concerned, however different they look. `year < 2019` and `year <= 2018` on
integer data are one predicate wearing two hats.

## Categorical and Boolean columns

Easy, and finite. A Boolean column yields one predicate (`col`) plus its
negation. A categorical column with *k* levels yields *k* equality predicates
plus *k* negations. `folds_split_C` has 4 levels, so 8 predicates.

Nothing interesting happens here. The interesting part is numeric.

## Numeric columns: the cardinality trap

The obvious move is to discretize — cut each numeric column into deciles, make a
predicate per bin, materialize a bitmap each. It is simple and it is wrong in two
directions at once.

Measured on `pans.teeth_bio` and `pans.teeth_traits`, over 28,886 sites:

| column | distinct values |
|---|---|
| `bio4_TSeason` | 8,990 |
| `bio12_PTotY` | 3,414 |
| `bio1_TMeanY` | 509 |
| `MEAN_HYP_1` | 199 |
| `MEAN_FCT_AL` | 75 |

**Too coarse.** Deciles on `bio4_TSeason` collapse 8,990 distinct values into 10
buckets. Every threshold the search might want lands inside a bucket and is
unreachable. Look at what ReReMi actually produced on the Bio data:

```
( 99.933 < v6 & 93.0 < v7 ) | v10 < -39.867
```

`99.933` is not a decile boundary. It is a cut point chosen during search,
positioned exactly where it separates the data best. Pre-binning forecloses that.

**Too fine.** Go the other way and allow every interval `a < v < b` and the count
is C(d, 2) ≈ d²/2. For `bio4_TSeason` alone that is **over 40 million interval
predicates**, for one column of one view. Materializing a 28,886-bit mask for
each is ~145 GB. For one column.

## The structure that dissolves it

Sort the entities by a column's value. Now consider the extent of `v < t` as
*t* sweeps upward: it starts empty, grows by one entity at each distinct value,
and ends full.

```
sorted by bio1_TMeanY:   e17  e03  e88  e12  e45  e91  ...
v < -8.2                 [                ]              prefix
v < 4.1                  [                          ]    longer prefix
```

Three consequences, and they are the whole design:

1. **There are only d+1 distinct threshold extents per column**, not 2^n. For
   `bio4_TSeason`, 8,991 — not 40 million.
2. **They are totally ordered by inclusion.** Every `v < t` extent is a prefix
   of the same permutation. A chain, not an arbitrary family.
3. **An interval extent is a contiguous slice** of that permutation.
   `a < v < b` is `prefix(b)` minus `prefix(a)` — a range, addressable by two
   integers.

So you do not store bitmaps for numeric predicates. You store **one sort
permutation per column**:

```
28,886 entities × 4 bytes = 116 KB per column
31 numeric columns        = 3.6 MB total
```

Every interval predicate on every numeric column, all 50-odd million of them,
is reachable from 3.6 MB — because a predicate is a *pair of indices into a
permutation*, and its mask is materialized on demand in O(n) by scattering a
slice.

This is also why threshold learning is tractable rather than exotic: candidate
cut points are just positions in the sorted order, so "find the best threshold"
is a scan over an array we already have.

## What this means for the search

The atomic predicate set is therefore not a fixed list to enumerate. It is:

- **Categorical / Boolean:** a small explicit list of masks. Materialize these.
- **Numeric:** a permutation per column, plus the rule that any `(i, j)` slice
  is a legal predicate.

A description's extent is built by combining materialized masks with
on-demand slices. Support is a popcount; Jaccard is two.

## Reporting back to SQL

A predicate carries its column and its cut values, so rendering is direct:

```sql
bio1_TMeanY > 4.2 AND bio1_TMeanY <= 18.7
```

The cut values should be reported as **actual data values**, not interpolated
midpoints — `99.933` in the ReReMi output is a value that occurs in the column.
That keeps the emitted SQL exactly reproducible against the source table.

This is why `ingest.ViewSchema` keeps `original` alongside the sanitized
`names`: BigQuery needs `MEAN_HYP_1`, and a human reading the finding needs
`MEAN_HYP:1`.

## Division of labour

**BigQuery** does what needs the whole table: joins, derived and aggregate
features (deciles, group statistics, window functions — the things that make
milestone 2's description language richer than flat attribute-value
conditions), and column extraction.

**numpy** holds the permutations and masks and runs the search.

Being honest about scale: at 28,886 rows, sorting client-side takes
milliseconds and BigQuery is not pulling its weight computationally. It earns
its place on derived features, on governance, and on tables where the extract
step actually matters. That is a deliberate bet on milestone 2, not a claim
about today.

## Open decisions

**Negation.** The teeth run sets `neg_query Positive`, i.e. no negated literals.
Negation doubles the predicate space and tends to produce descriptions that are
harder to read — worth matching the published setting first and revisiting.

**Minimum support.** Slices near the ends of a permutation cover very few
entities. Those are exactly where spurious high-Jaccard pairs live, and where
small-support findings become quasi-identifiers. The threshold is a floor on
slice length, and it is a privacy control as much as a statistical one. The
teeth run uses `min_itm_in 0.01`, `min_itm_out 0.6`.

**Missing values.** `NULL` is neither inside nor outside an interval. A third
mask per column, or exclusion up front — undecided, and it changes what
`NOT p` means.
