# Mining without a supplied partition

What happens when every column is available to either side, and why the result
is not what a stronger search would fix.

## Measurements

Three datasets, every column offered to both sides, disjointness enforced per
redescription. `min_support 0.01`, `min_uncovered 0.6`, `max_var` 4 and 2.

| | entities | columns | findings | Jaccard min / med / max |
|---|---|---|---|---|
| teeth | 28,886 | 30 | 447 | 0.296 / 0.814 / 1.000 |
| asia neogene | 6,404 | 27 | 428 | 0.458 / 0.845 / 1.000 |
| world bank | 217 | 52 | 1,308 | 0.436 / 0.847 / 1.000 |

Every column appears somewhere in the output on all three, so the search is not
ignoring parts of the space. What it does is concentrate:

| dataset | most frequent columns |
|---|---|
| teeth | `bio11_TMeanColdQ` in 137 of 447, `bio6_TMinColdM` in 122 |
| asia | `bio11_TMeanColdQ` in 159 of 428, `bio9_TMeanDryQ` in 115 |
| world bank | `life expectancy` in 327 of 1,308, `under-5 mortality` in 318 |

A handful of columns carry a third of the output. These are the columns most
correlated with everything else, and Jaccard maximisation walks toward them.

## Findings do not separate along the semantic split

Counting findings whose two sides fall entirely on opposite halves of the split
a person would draw — teeth against climate, economy against health:

| dataset | pure opposite-sided findings |
|---|---|
| teeth | **0** of 447 |
| asia neogene | **0** of 428 |
| world bank | 14 of 1,308 |

Descriptions mix domains freely, because nothing asks them not to. Given a
description mostly made of climate columns, the extension that most improves
Jaccard is usually another climate column, and the search takes it.

## This is the objective, not the search

The tempting reading is that a greedy search is too weak and a stronger one
would do better. The measurements point the other way.

The drift is not a failure to find high-scoring pairs — it is a success at
finding them. Columns within one instrument correlate strongly with each other,
so descriptions built from a single instrument reach high Jaccard easily and
legitimately. A search with more budget, or a better one, finds *more* of those,
faster. Strengthening the search strengthens the attractor.

What separates a useful finding from a drifted one is not its score. Both are
real overlaps. The difference is whether the two sides say something
*independent* about the entities, and Jaccard cannot see independence.

So the lever is the objective or a constraint on it, not the search strategy.

## A partition can be derived rather than supplied

Splitting columns by correlation structure needs no knowledge of what the
columns mean, and on one dataset it nearly recovers the split a domain expert
would draw:

| dataset | derived cluster sizes | agreement with the semantic split |
|---|---|---|
| teeth | 19 / 11 | **87%** |
| asia neogene | 22 / 5 | 67% |
| world bank | 49 / 3 | 54% |

Teeth is encouraging: correlation alone puts the dental and climate variables
into nearly the right two groups, because they *are* two instruments and
instruments cohere internally. Asia and World Bank are not — both collapse into
one large cluster and a small remainder, which is the signature of a single
correlated block rather than two balanced views.

The clustering here is deliberately crude: seed on the least-correlated pair of
columns, then assign each remaining column to whichever seed it correlates with
more strongly, using pairwise-complete correlation so that a column with any
missing value is not discarded. A real method would not use two clusters by
assumption, and would not pick seeds this way.

87% column accuracy does not survive contact with the search. Mining teeth under
the derived split rather than the supplied one:

| partition | findings | best Jaccard | semantically pure cross-side |
|---|---|---|---|
| supplied | 73 | 0.849 | 73 / 73 |
| derived, 87% correct | 96 | 0.774 | **4 / 96** |

Two columns of thirty are misplaced — `MEAN_FCT_AL` and `MEAN_FCT_OL`, both
dental traits landed on the climate side. They account for 61 of the 92 impure
findings.

## Misclustering is adversarial, not random

Those two columns are misplaced *because* they correlate with climate. They are
also the dental columns the search uses most: they appear in 36 and 46 of the 73
findings under the supplied partition, where they are correctly placed.

That is the same fact twice. A column that carries signal across two instruments
correlates with both, so a correlation clusterer cannot tell which side it
belongs to — and it is exactly the column a Jaccard-maximising search reaches
for, because it is where the cross-instrument agreement lives.

So the errors a derived partition makes are not spread evenly over columns that
matter little. They concentrate precisely on the columns that carry the finding,
and two of them are enough to take purity from 100% to 4%. Better clustering
does not obviously help: the ambiguity is a property of the column, not a
shortcoming of the method measuring it.

## Why dependency filtering is not the lever either

Removing redescriptions explained by a functional dependency addresses a
different problem. Of 447 unpartitioned findings on teeth, dependencies explain
**3** — the exact compositional identities. Those take the top of the ranking,
which matters for presentation, and removing them leaves 444 findings of which
still none separate cleanly.

The drift is not built out of dependencies. It is built out of ordinary strong
correlation among columns measuring the same thing, which is not a defect in the
data and not something to filter away.

## What this does not settle

Whether the correlation structure that makes an instrument cohere is the same
structure that makes a redescription uninteresting. They look alike here, and
that may be a property of these datasets — all three pair a small measurement
panel against a large environmental or outcome panel — rather than a general
one.
