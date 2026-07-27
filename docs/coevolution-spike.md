# Population search for redescriptions — feasibility

Whether the evolutionary subgroup discovery line transfers, and what shape a
population approach would have to take.

## What transfers from evolutionary subgroup discovery

SDIGA, NMEEF-SD and MESDIF are the established population methods for the
neighbouring task. Their machinery transfers directly:

- **Chromosome as a rule in disjunctive normal form.** Our `Description` is
  already this, as a tree of literals under AND and OR.
- **Multi-objective selection.** NMEEF-SD is NSGA-II with objectives for quality
  and interpretability. We have obvious objectives beyond Jaccard: support,
  description length, attribute disjointness.
- **Iterative rule learning with coverage removal.** SDIGA evolves one rule,
  removes the entities it covers, and repeats. That is the same idea as barring
  and re-seeding, applied to findings rather than to column pairs, and it is
  better founded.
- **Crossover and mutation over rule structure.** Swapping conditions between
  parents, perturbing a bound, exchanging an attribute.

## What does not transfer, and it is the important part

Subgroup discovery scores a rule **against a fixed target**. The label is known,
the fitness function is explicit, and every individual is evaluated
independently of every other.

Redescription mining has no target. A description's quality is defined by
*another description that is also being searched for*. Fitness is an interaction
between two things that are both moving.

That is not a standard genetic algorithm with a different fitness function. It
is **cooperative coevolution**, where individuals are evaluated through direct
interaction with members of a coevolving population rather than by an explicit
objective. The pattern already exists in rule discovery: CORE coevolves rules
and rule sets in two cooperative populations.

So the extrapolation is: take the representation and operators from the subgroup
discovery line, and the evaluation structure from coevolution. Neither alone is
enough.

## Why this addresses what we measured

The engine we have hill-climbs a **locked pair**: both descriptions advance
together, one literal at a time, to the nearest local optimum, once per seed. A
trace on teeth showed a cleanly separated redescription at Jaccard 0.7571 giving
up its separation on the next step for a gain of 0.0126, with no mechanism to
revisit that choice.

Two populations break the lock:

- Each side varies **independently**. A good left description is not tied to the
  right description it was discovered with, and can be tried against every
  member of the other population.
- **Crossover reuses partial structure.** Under hill-climbing, a good left
  description found from one seed cannot inform any other pairing. Under
  crossover it can.
- **Stochasticity permits recovery.** A step that trades separation for 0.0126
  is not final; mutation and re-pairing give the lineage other trajectories.

## Shape of the spike

Two populations, `left` and `right`, of `Description` trees over the same
entities.

**Evaluation.** An individual's fitness is its best Jaccard against a sample of
the opposing population, subject to the support floor and the uncovered floor.
Sampling rather than exhaustive pairing keeps evaluation linear in population
size.

**Variation.** Crossover exchanges subtrees between two descriptions from the
same population. Mutation perturbs an interval bound, replaces a column, or adds
or drops a literal.

**Selection.** Non-dominated sorting over Jaccard and support, so small perfect
findings and large approximate ones both survive rather than the former winning
outright.

**Archive.** Findings are kept in an archive keyed by extent, which doubles as
the novelty signal the original design called for.

## Known failure modes, from the coevolution literature

Worth naming before they are diagnosed as bugs.

**Disengagement.** One population outpaces the other, every pairing scores the
same, and the fitness signal disappears. Likely here, since a description
matching nothing scores zero against everything.

**Cycling.** Populations chase each other without improving.

**Mediocre stable states.** Both populations settle at mutually convenient but
globally poor descriptions — which is the coevolutionary analogue of the drift
already observed, and the reason a novelty archive is a component rather than a
refinement.

## First run

Crime data, 52 columns, random initial populations, single-objective selection
on Jaccard, archive used only as storage.

| population / generations | findings | time | best | median | separated |
|---|---|---|---|---|---|
| 60 / 25 | 593 | <1s | 0.684 | 0.254 | 63 (11%) |
| 200 / 200 | 5,546 | 7s | 0.780 | 0.400 | 189 (3%) |
| 400 / 800 | 27,383 | 214s | 0.926 | 0.544 | 386 (1%) |

Quality rises with scale and separation falls with it. The strongest finding at
the largest setting has socio-economic columns on both sides. The 11% separation
at the smallest setting is an under-converged population, not a property of the
method.

So a stochastic, uncoupled, population search converges on the same attractor as
a deterministic coupled hill-climb. Two structurally unrelated searches reaching
the same failure is evidence about the objective rather than about either
search.

That is not yet a verdict on population methods. This run has single-objective
selection and uses the archive as storage — the two components the design above
names as counterweights to drift, novelty pressure and multi-objective
selection, are exactly the ones not built. What it establishes is that
population mechanics alone do not help, which narrows what to build next.

Speed is the encouraging part: 27,383 candidate findings in 214 seconds, against
439 from the hill-climb in 90 on the same data.

## What the spike must answer

1. Does a two-population run find the cross-instrument redescriptions that the
   coupled hill-climb cannot reach? On crime, the target is known: a supplied
   partition reaches 0.867 where the unconstrained hill-climb exhausts at 0.272.
2. Does it find them **without** being given the partition?
3. Does evaluation cost stay tractable, given fitness requires pairing against a
   sample of the other population every generation.
