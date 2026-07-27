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

That 87% is the strongest evidence that the zero-knowledge path is reachable. It
is one dataset, with a placeholder algorithm, and it does not yet translate into
findings: applying the derived split as a filter yields 1 pure opposite-sided
finding on teeth, 7 on asia, 1 on world bank. Deriving the views is a different
problem from mining under them.

## What this does not settle

Whether the correlation structure that makes an instrument cohere is the same
structure that makes a redescription uninteresting. They look alike here, and
that may be a property of these datasets — all three pair a small measurement
panel against a large environmental or outcome panel — rather than a general
one.
