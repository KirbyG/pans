# How the literature searches

What the published methods actually do at each phase, and which parts they leave
open. Recorded because our engine should differ from them deliberately rather
than accidentally.

## Every method has the same two phases

**Match**, then **extend**. Candidate pairs are found by comparing supports
across attribute pairs, and then those pairs are grown into larger queries. The
methods differ in how they do each, not in the shape.

## The extension phase is coupled everywhere

**ReReMi** (Galbrun & Miettinen) grows a redescription by finding the best
atomic extension to either side at each step.

**Fier** ([Karjalainen, Galbrun & Miettinen, ECML-PKDD 2024](https://arxiv.org/abs/2406.04148))
accelerates both phases with locality-sensitive hashing, and states the
structure plainly: the two queries grow as a linked pair, a priority queue holds
redescriptions ordered by accuracy, and the extension maximising Jaccard is
selected and pushed back for further extension.

**CLUS-RM** (Mihelčić et al.) alternates rather than uncouples: predictive
clustering trees are trained on one view using the other view's rules as
targets, then the roles swap. Coarser granularity — whole trees rather than
single literals — and still coupled.

So a pair of queries advancing together under a Jaccard-maximising step is the
common structure, not a simplification of one.

## Scheduling differs from ours

Fier keeps a *global* priority queue and always extends the best partial
redescription available. Independent hill-climbs from each seed, taken to a
local optimum one at a time, reach the same local optima in a different order —
the difference is which work happens first, not what is reachable.

## Randomised search over redescriptions is published, by these same authors

An earlier version of this file claimed no published method uses randomness as a
search strategy over redescriptions. That was wrong, and the correction matters
because it removes a novelty claim rather than qualifying one.

**Serenade** (Karjalainen, Galbrun & Miettinen, KDID workshop at ECML-PKDD 2022,
CEUR Vol-3334) is a greedy redescription miner whose extension step is *sampled*
rather than maximised: a candidate is drawn with probability proportional to
`exp(ε · f)`, implemented by weighted reservoir sampling. The motivation is
differential privacy and ε is a privacy budget, but the mechanism is a Boltzmann
weight over candidate extensions. Same three authors as Fier, two years earlier.

What Serenade does not do is treat that sampling as a source of *diversity*:
there is no multi-run union, no deduplication criterion and no yield curve. Its
candidate set also includes the unextended redescription, so it can stop
stochastically.

Randomised seeding is older still. Ramakrishnan & Zaki (2009) randomly partition
entities to initialise the search; CLUS-RM initialises from clusters formed by
discriminating the data against randomised copies of itself.

**ReReMi is a beam search, not a hill-climb.** The 2017 SpringerBriefs volume
gives its parameters as a number of initial candidates and a beam width, keeping
the top candidates at each step "instead of focusing on the single best
improvement". Ours keeps one. That is a difference to state deliberately rather
than a similarity to claim.

What Fier says about its own limits is narrower than this file used to report:
one sentence that its probabilistic nature means it does not guarantee returning
the best initial pairs nor the (locally) best extensions. That is a statement
about dropping approximation guarantees. Fier does not discuss local optima,
beam search, restarts or anytime behaviour anywhere.

## k-way redescriptions are published

Mihelčić & Šmuc, *Approaches For Multi-View Redescription Mining* (arXiv
2006.12227, IEEE Access), defines a redescription as `R = (q_1, …, q_n)` over n
disjoint views, scored by exactly the generalized Jaccard
`|⋂ supp(q_i)| / |⋃ supp(q_i)|`, with a binomial p-value generalised over n
queries and a worked four-view example. They separately define and benchmark
against the naive composition of two-view results, so the weaker reading of
"multi-view" is anticipated there and rejected.

It has not been demonstrated at scale: their datasets are 141, 1,061 and 92
entities.

## What is not published: accumulation

No method treats run-to-run variance as a yield to be harvested. Fier reports
averages over five runs — it runs a randomised algorithm repeatedly and
*averages*, discarding exactly the cross-run diversity an accumulator would keep.

"Anytime" is claimed, by Siren (Galbrun & Miettinen, TKDD 12(1), 2018), and there
it means progressive delivery over a terminating candidate list: results appear
as they are found, until the process completes or is stopped. The job still ends
when its fixed initial candidates are exhausted. There is no yield curve and no
claim that further compute keeps producing distinct findings.

Anytime pattern mining with measured time-against-quality behaviour is
established next door in subgroup discovery — Bosc et al. (DAMI 2018, Monte
Carlo tree search) and Belfodil et al. (ECML-PKDD 2018, RefineAndMine). Both
plot the *quality of the best pattern* against time, under guarantees. A count
of distinct findings against cumulative compute is a different curve.

Evolutionary methods are well developed for the neighbouring task of subgroup
discovery — NMEEF-SD, MESDIF, SDIGA, all population-based with crossover — where
a description is scored against a target rather than against another
description. The pairwise objective does not appear to have received the same
treatment.

## Numerical attributes

Fier pre-discretises into equal-height buckets, typically 40 to 50. For
extension it uses several bucket schemes at once, doubling the count
iteratively, specifically to avoid committing to a single discretisation.

That sits between a fixed bucketing and searching every distinct value: it
neither fixes the resolution in advance nor pays for full resolution
everywhere.

## What "large" means in this field

Fier's benchmark table, largest first: CMS at 116,395 rows (a synthetic
expansion of 7,199) against 152 numeric and 452 numeric attributes; MammalsW at
54,013 rows, 48 numeric against 4,754 Boolean; DentalW at 28,886, 11 against 19.
Full-pipeline time and yield: MammalsW 3,401s → 71 redescriptions under ReReMi
against 333–901s → 11–32 under Fier; DentalW 3,063s → 93 against 199–549s →
140–223. Single-threaded, on a 128-core 1 TB machine.

Two calibrations, not to be conflated. In *rows*, large means 10⁴ to 10⁵. In
*output*, a run returns tens to low hundreds of redescriptions — and those counts
are post-redundancy-filtering, so any count of ours compared against them has to
be filtered at least as hard to be a like-for-like number.

## Shared benchmarks

Fier reports on DentalW and DentalA, EuroClim, MammalsW, Ethno, VAA and five CMS
variants. The dental and mammal datasets are ones we already hold, so timings
and accuracies are directly comparable. They report DentalW dropping from 66
minutes under ReReMi to 12 under Fier, with initial pairs found 10 to 100 times
faster.
