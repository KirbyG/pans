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

## Local optima are acknowledged and unaddressed

Fier states that its probabilistic nature means it does not guarantee returning
the best initial pairs nor the locally best extensions. The limitation is named;
no alternative is proposed. Beam search, restarts, population methods and
crossover do not appear.

Stochasticity does appear, but only in *matching*: minhash and LSH are
randomised. No published method uses randomness as a search strategy over
redescriptions.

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

## Shared benchmarks

Fier reports on DentalW and DentalA, EuroClim, MammalsW, Ethno, VAA and five CMS
variants. The dental and mammal datasets are ones we already hold, so timings
and accuracies are directly comparable. They report DentalW dropping from 66
minutes under ReReMi to 12 under Fier, with initial pairs found 10 to 100 times
faster.
