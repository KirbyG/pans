# Reproducing published redescriptions

What it means for this implementation to be correct, and how that is checked
against work that already exists.

## Why reproduce at all

Redescription mining has published results, reference implementations, and
datasets. An implementation that finds *plausible* redescriptions has
demonstrated nothing — plausibility is the failure mode, not the success
criterion, because a search over hundreds of millions of predicates will always
return something that reads well.

The only cheap check that carries information is agreement with a run whose
answer is already known.

## The oracle

`python-clired`, the command-line companion to Siren, implements ReReMi. It
serves two distinct roles and they should not be conflated:

**As a baseline** it is what results are compared *against* — a claim that a new
method finds better or deeper redescriptions is a claim relative to it.

**As an oracle** it is what correctness is checked *with*. Given identical data
and parameters, a disagreement is a bug in one of the two implementations, and
the burden is on the newer one. This role is the more valuable of the two and it
is available before any novel work exists.

The distinction matters because the two roles have opposite failure modes. A
baseline that is too weak flatters the result. An oracle that is too weak hides
defects.

## What makes a dataset usable as an oracle

Three things, and most published datasets supply only one or two:

1. **The data**, in a form the reference implementation reads.
2. **The parameters** of the published run.
3. **The expected output**, at the granularity of individual redescriptions.

Without (2), a mismatch is uninterpretable: the implementation may be wrong, or
the parameters may simply differ, and there is no way to tell which from the
result alone. Without (3), only summary statistics can be compared, which will
agree by coincidence more often than they should.

## Levels of agreement

Reproduction is not binary. In descending order of strength:

**Identical redescription sets.** Same descriptions, same extents, same Jaccard
values. Achievable only when the algorithm is deterministic and the parameters
are fully specified.

**Identical extents, different syntax.** The same row sets described differently
— `year < 2019` versus `year <= 2018`. This is full semantic agreement and is
the strongest result worth expecting across implementations, since two
descriptions with the same extent are the same finding.

**Matching distribution.** The same number of redescriptions in the same Jaccard
bands, without pairwise correspondence. Consistent with a correct
implementation, also consistent with a subtly wrong one.

**Matching best score alone.** Nearly uninformative. A single number agreeing is
weak evidence when the search space is large.

A mismatch is more informative than a match, and its *shape* localizes the
cause. Scores uniformly low with larger supports points at a looser support
constraint. Scores matching but supports differing points at the extent
computation. A few redescriptions matching exactly and the rest absent points at
search termination rather than at scoring.

## Determinism

A comparison at the level of individual redescriptions requires the run to be
repeatable. Sources of variation to eliminate before treating a mismatch as
evidence of anything:

- Seeded random number generation, recorded alongside results.
- Stable tie-breaking. Two predicates with equal score must be ordered by
  something other than dictionary or set iteration order.
- Stable sorting when building cut points, so equal values retain a fixed
  arrangement.
- Floating-point associativity. Summing a mask in a different order can change
  the last bits of a Jaccard value, which matters when results are ranked by it.

Without these, re-running the same code disagrees with itself and no external
comparison means anything.

## Extent-level checking

Comparing redescription *sets* is the end of the process, not the beginning. The
cheaper and sharper check is at the level of a single extent: take a description
the reference implementation emitted, parse it, evaluate it here, and compare
the row set.

This isolates the extent machinery — discretization, cut points, tie handling,
missing values — from the search. Search bugs and evaluation bugs produce
similar-looking end results and want separating. A published output file is a
corpus of descriptions with known extents, which makes this test available
without running the reference implementation at all.

## Formats and drift

The reference implementation and its published outputs are artifacts of specific
software versions. Two recurring hazards:

**A released version may differ from its own repository.** Behaviour reproduced
against a package installed from an index is not necessarily the behaviour of
the code at the head of its source repository, and defects fixed upstream may
not be released.

**Metadata rides inside data files.** The clired CSV format carries an optional
`enabled_col` row marking which variables participate in mining, and a type
annotation appended to the header. Both are data to a naive reader and neither
is data. Silently ingesting them produces a table that looks right and mines
wrong.

Anything discovered about a specific version belongs in the record next to the
result it affected, since the result is only meaningful together with it.

## The negative results matter

Not all published datasets are obtainable. Hosts move, links rot, and data
distributed only through a paper's institutional page can disappear entirely
while the paper remains citable.

A dataset that cannot be obtained cannot be reproduced against, and recording
which those are is as much a part of the reproduction record as the runs that
succeeded — it bounds which published claims are checkable at all, and prevents
the same search being repeated.
