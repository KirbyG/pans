# Reading

What has been read, what each source settles, and what we are still exposed on.

This file exists because a novelty claim is cheap to make and expensive to
retract. `docs/prior-search-strategies.md` carried the sentence "No published
method uses randomness as a search strategy over redescriptions" until a check
found that Galbrun's own group published exactly that in 2022. The cost was not
the sentence; it was the spike built on top of it.

**The rule this file exists to serve:** a claim that something is unpublished
carries the citation that settles it, or it says it has not been checked. Both
are acceptable in a doc. Neither is optional.

## The core, read

**Galbrun & Miettinen, *Redescription Mining*, SpringerBriefs 2017.** The
textbook. Settles what ReReMi actually is: a beam search parameterised by
initial-candidate count `k_p` and beam width `k_i`, keeping the top candidates at
each step "instead of focusing on the single best improvement". Read this before
describing our search as a variant of theirs (#47). Also the source of the shared
vocabulary — description, support, extent, quality measure.

**Galbrun & Miettinen, "Redescription Mining: An Overview."** The short version
of the same. A copy is on disk at `docs/GM17_redescriptiona.pdf`.

**Fier: Karjalainen, Galbrun & Miettinen, ECML-PKDD 2024**
([arXiv 2406.04148](https://arxiv.org/abs/2406.04148)). Current speed
state-of-the-art; LSH and minhash in the *matching* phase. Settles two things.

What "large" means: CMS at 116,395 rows (a synthetic expansion of 7,199) against
152 and 452 numeric attributes; MammalsW at 54,013 rows, 48 numeric against
4,754 Boolean; DentalW at 28,886. Single-threaded on a 128-core, 1 TB host.
Full-pipeline time and yield: MammalsW 3,401s → 71 redescriptions under ReReMi
against 333–901s → 11–32 under Fier; DentalW 3,063s → 93 against 199–549s →
140–223. Output is *tens to low hundreds* per run, after redundancy filtering.

And that the field averages rather than accumulates: Fier reports averages over
five runs of a randomised algorithm, discarding the run-to-run diversity.

Fier does **not** discuss local optima, beam search, restarts or anytime
behaviour. Its one statement about its own limits is that its probabilistic
nature means it does not guarantee returning the best initial pairs nor the
(locally) best extensions — a note about dropping approximation guarantees.
Citing it as conceding a local-optima problem does not survive a grep.

**Serenade: Karjalainen, Galbrun & Miettinen, KDID @ ECML-PKDD 2022**, CEUR
Vol-3334. Settles that a *sampled* extension step is published: a candidate is
drawn with probability proportional to `exp(ε · f)` by weighted reservoir
sampling. Motivated by differential privacy, ε being a privacy budget, but the
mechanism is a Boltzmann weight over candidate extensions. Same three authors as
Fier, two years earlier. What it does not do is treat that sampling as a source
of diversity — no multi-run union, no deduplication criterion, no yield curve.

**Mihelčić & Šmuc, "Approaches For Multi-View Redescription Mining"**
([arXiv 2006.12227](https://arxiv.org/abs/2006.12227), IEEE Access). Settles that
k-way redescriptions are published in the strong sense: `R = (q_1, …, q_n)` over
n disjoint views, scored by the generalized Jaccard
`|⋂ supp(q_i)| / |⋃ supp(q_i)|`, with a binomial p-value generalised over n
queries and a worked four-view example. They separately define and benchmark the
naive composition of two-view results, so the weaker reading of "multi-view" is
anticipated there and rejected. Never demonstrated above ~1,061 entities — their
datasets are 141, 1,061 and 92.

**Siren: Galbrun & Miettinen, TKDD 12(1), 2018.** Settles the word "anytime",
which is claimed there and means progressive delivery over a *terminating*
candidate list — results appear as they are found until the process completes or
is stopped. No yield curve, and the job still ends when its fixed initial
candidates are exhausted.

## Not read, and what each could overturn

**Mihelčić & Miettinen, "Differentially private tree-based redescription
mining," DMKD 37(4), 2023.** Paywalled. Tree-based DP methods normally use the
exponential mechanism for split selection, which would be a third instance of
randomised search in this literature. Treat any novelty claim about randomised
search as unsettled until this is read. Code is on Zenodo, record 7599161.

**Fier as published** (ECML-PKDD 2024, LNCS, doi 10.1007/978-3-031-70368-3_8).
The numbers above are from arXiv v1; the two have not been diffed.

**CLUS-RM, Mihelčić et al., original papers.** Runtimes quoted here for that
lineage come second-hand from the multi-view paper rather than from source.

**"Redescription Model Mining"** ([arXiv 2107.04462](https://arxiv.org/abs/2107.04462)).
Not read; bearing unknown.

## Adjacent fields, worth borrowing from

Randomised *search* is standard next door in subgroup discovery and pattern-set
mining, and that is where the techniques we want already exist.

**Bosc, Boulicaut, Raïssi & Kaytoue, "Anytime Discovery of a Diverse Set of
Patterns with Monte Carlo Tree Search," DAMI 2018**
([arXiv 1609.08827](https://arxiv.org/abs/1609.08827)). The closest intellectual
neighbour: MCTS proposed explicitly to fix *lack of diversity*, and its abstract
notes existing approaches already use beam search, sampling and genetic
algorithms. Does not mention redescription mining.

**Belfodil et al., "Anytime Subgroup Discovery in Numerical Domains with
Guarantees," ECML-PKDD 2018.** Anytime with error bounds. Note what is plotted:
quality of the best pattern against time. A count of *distinct findings* against
cumulative compute is a different curve, and neither field appears to plot it.

**Evolutionary subgroup discovery** — NMEEF-SD, MESDIF, SDIGA (Carmona,
González, del Jesus & Herrera). Population-based with crossover, against a
target rather than against another description.

## For the directions this is heading

**Text-to-SQL, for #14.** BIRD (bird-bench.github.io) is the instrument: 95
databases, 12,751 questions, and it ships a human-written *external knowledge*
hint per question precisely because a schema does not say what its columns mean.
That makes the experiment sharp — whether mined findings substitute for the
human hint — rather than a vague claim about helpfulness. Spider 2.0 is the
warehouse-scale version, against real BigQuery and Snowflake.

**Functional dependency discovery.** TANE, and HyFD (Papenbrock & Naumann,
SIGMOD 2016) for the modern one, plus the approximate-FD literature. Relevant
twice over: #3 wants these filtered out, and if the product is compression they
are the output rather than the noise.
