# Reproducing published redescriptions

The full path from a published paper to an exact numerical check, and what
breaks along it.

## Why reproduce at all

An implementation that finds *plausible* redescriptions has demonstrated
nothing. Plausibility is the failure mode, not the success criterion — a search
over hundreds of millions of predicates will always return something that reads
well, and a human reading a finding about a domain they know will supply the
explanation themselves.

The only cheap check that carries information is agreement with a run whose
answer is already known.

## Oracle and baseline are different jobs

`python-clired`, the command-line companion to Siren, implements ReReMi. It
serves two roles that should not be conflated:

**As a baseline** it is what results are compared *against*. A claim to find
better or deeper redescriptions is a claim relative to it.

**As an oracle** it is what correctness is checked *with*. Given identical data
and parameters, a disagreement is a defect in one of the two implementations,
and the burden is on the newer one.

The distinction matters because the failure modes are opposite. A baseline that
is too weak flatters the result; an oracle that is too weak hides defects. The
oracle role is also available first, since it needs no novel work to exist.

## What makes a dataset usable as an oracle

Three things, and most published datasets supply only one or two.

1. **The data**, in a form the reference implementation reads.
2. **The parameters** of the published run.
3. **The expected output**, at the granularity of individual redescriptions.

Without (2) a mismatch is uninterpretable — the implementation may be wrong, or
the parameters may simply differ, and the result alone cannot distinguish them.
Without (3) only summary statistics can be compared, and those agree by
coincidence more often than they should.

The teeth/ecometrics dataset supplies all three: two views over 28,886 sites,
a `preferences.xml` recording the published run, and 384 redescriptions each
carrying its own contingency table.

## Obtaining the data is itself a research step

Published datasets are distributed through institutional pages, paper
supplements and code archives, and those decay independently of the papers that
cite them. Hosts are retired, project pages move, and a personal page may
redirect to an empty successor while the resource subdirectory beneath it still
serves files.

Two consequences worth planning around:

**The canonical dataset may not be on the project's own site.** Data can end up
bundled inside a code archive rather than published as data, in a legacy format
the current tooling no longer reads.

**Some published results are not checkable at all.** A dataset that cannot be
obtained cannot be reproduced against. Recording which those are is part of the
reproduction record — it bounds which claims are verifiable and stops the same
search being repeated.

## Metadata rides inside the data files

The clired CSV format carries two pieces of metadata that a naive reader
consumes as data:

- an optional second row beginning `enabled_col`, marking with `T`/`F` which
  variables take part in mining;
- a type annotation appended to the header line, as `varN # type=B`.

Schema autodetection handles neither. It types every column as text because of
the `T`/`F` row, and drops variable names containing characters the warehouse
disallows — which, in these datasets, is most of them. The result is a table
that looks loaded and mines wrong.

Disabled columns also need not be numeric. A disabled column can hold labels
where its neighbours hold measurements, so a schema that assumes all non-key
columns are numeric fails at load. Disabled columns are metadata of unspecified
type; treating them as text and keeping them is better than dropping them, since
fold assignments live there.

## Aligning variables

Queries name variables positionally — `v0`, `v1`, … — over the *mineable*
columns of one view. Reconstructing that numbering requires knowing which
columns are mineable, and the answer is narrower than "enabled":

- the identifier column is excluded;
- columns disabled by the mask are excluded;
- **coordinate columns are excluded**, even though they are enabled and numeric.
  Longitude and latitude are carried for mapping, not mining, and take no
  position in the numbering.

Alignment can be verified before any evaluation, by comparing the range of
bounds a variable takes across the published queries against the range of each
candidate column. A variable whose bounds run 0.667–1.000 belongs to the column
whose values run 0.600–1.000, not to one running 0.000–0.400. The signature is
distinctive enough to identify the mapping outright.

## Bounds are inclusive

Query syntax renders every comparison with `<`, and every comparison is
inclusive.

This is not cosmetic and it is not guessable from the syntax. Bounds are chosen
at values that occur in the column, so a strict reading makes a literal like
`1.0<v3` empty whenever 1.0 is that column's maximum — and the reference
implementation does emit such literals, which it would not if they selected
nothing.

The contingency tables settle it. Reading both bounds as inclusive reproduces
all 384 published redescriptions exactly. Each of the other three readings
reproduces none.

| lower | upper | exact agreement |
|---|---|---|
| `>=` | `<=` | **384 / 384** |
| `>=` | `<` | 0 / 384 |
| `>` | `<=` | 0 / 384 |
| `>` | `<` | 0 / 384 |

The all-or-nothing shape is itself informative: a single wrong bound direction
perturbs nearly every redescription, so this check has no ambiguous middle.

## The check

Each published redescription reports counts over four regions: entities in the
left description only, the right only, both, and neither. The reported accuracy
is the Jaccard index over the first three,

```
acc = both / (left_only + right_only + both)
```

which recovers the published value exactly and identifies which count is the
intersection — worth confirming rather than assuming, since column order in the
output is not self-describing.

Re-deriving those integers from our own evaluation checks parsing, column
alignment, comparison semantics, tie handling and missing-value treatment, and
does it **without running any search**. That separation is the point: search
defects and evaluation defects produce similar-looking end results, and a
published output file is a corpus of descriptions with known extents, available
without running the reference implementation at all.

This check lives in `tests/test_reproduction.py`. The data is not in the
repository; the tests skip unless `PANS_BENCHMARK_DIR` points at it.

## Levels of agreement

Reproduction is not binary. In descending order of strength:

**Identical redescription sets** — same descriptions, same extents, same scores.
Available only when the algorithm is deterministic and parameters are fully
specified.

**Identical extents, different syntax** — the same row sets described
differently, as `year < 2019` and `year <= 2018` describe the same rows. This is
full semantic agreement, and is the strongest result worth expecting *across*
implementations, since two descriptions with the same extent are one finding.

**Matching distribution** — the same number of redescriptions in the same score
bands, without pairwise correspondence. Consistent with a correct
implementation, and also with a subtly wrong one.

**Matching best score alone** — nearly uninformative when the search space is
large.

## Mismatches localize

The *shape* of a disagreement says where to look:

| symptom | suspect |
|---|---|
| scores uniformly low, supports larger | support constraint |
| scores match, supports differ | extent computation |
| a few exact matches, the rest absent | search termination |
| all-or-nothing across every record | comparison semantics or column alignment |
| one variable's records wrong, others fine | that column's alignment or type |

A mismatch is more informative than a match. A match on one number is weak
evidence; a mismatch with a consistent shape points at a specific stage.

## Determinism

Comparing individual redescriptions requires the run to be repeatable. Sources
of variation to eliminate before treating a mismatch as evidence:

- Seeded random number generation, recorded with the results.
- Stable tie-breaking. Two predicates with equal score must be ordered by
  something other than dictionary or set iteration order.
- Stable sorting when building cut points, so equal values keep a fixed
  arrangement.
- Floating-point associativity — summing a mask in a different order can move
  the last bits of a score, which matters when results are ranked by it.

Without these, a run disagrees with itself and no external comparison means
anything.

## Released versions drift from their source

Behaviour reproduced against a package installed from an index is not
necessarily the behaviour of that project's source repository. Defects fixed
upstream may be unreleased, and defects present in a release may be absent from
the code that appears to be its source.

Anything discovered about a specific version belongs in the record beside the
result it affected, because the result is only meaningful together with it.
