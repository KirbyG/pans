# Mining without a supplied partition

Every column offered to either side, disjointness enforced per redescription.
Three experiments and what each measured.

## Baseline

`min_support 0.01`, `min_uncovered 0.6`, `max_var` 4 and 2.

| | entities | columns | findings | Jaccard min / med / max |
|---|---|---|---|---|
| teeth | 28,886 | 30 | 447 | 0.296 / 0.814 / 1.000 |
| asia neogene | 6,404 | 27 | 428 | 0.458 / 0.845 / 1.000 |
| world bank | 217 | 52 | 1,308 | 0.436 / 0.847 / 1.000 |

Every column appears somewhere in the output on all three, so the search covers
the space. It also concentrates: `bio11_TMeanColdQ` is in 137 of 447 teeth
findings, life expectancy in 327 of 1,308 world bank ones.

Counting findings whose two sides fall entirely on opposite halves of the split
a domain expert would draw — teeth against climate, economy against health:

| dataset | separated findings |
|---|---|
| teeth | 0 of 447 |
| asia neogene | 0 of 428 |
| world bank | 14 of 1,308 |

Descriptions mix freely. Given a description mostly made of climate columns, the
extension that most improves Jaccard is usually another climate column.

## Experiment: derive the partition from correlation

Cluster columns by pairwise correlation and mine under the result, so the split
comes from the data rather than from a person.

| dataset | derived cluster sizes | columns matching the semantic split |
|---|---|---|
| teeth | 19 / 11 | 87% |
| asia neogene | 22 / 5 | 67% |
| world bank | 49 / 3 | 54% |

Teeth clusters well — dental and climate variables are two instruments, and
instruments cohere internally. Mining under that derived split:

| partition | findings | best | separated |
|---|---|---|---|
| supplied | 73 | 0.849 | 73 / 73 |
| derived, 87% correct | 96 | 0.774 | 4 / 96 |

Two columns of thirty are misplaced, `MEAN_FCT_AL` and `MEAN_FCT_OL`, and they
account for 61 of the 92 unseparated findings.

**The errors concentrate where they cost most.** Those two columns are misplaced
*because* they correlate with climate, and they are also the dental columns the
search uses most — appearing in 36 and 46 of the 73 findings when correctly
placed. A column carrying signal between two instruments correlates with both,
so a clusterer cannot place it, and it is exactly the column a
Jaccard-maximising search reaches for. Improving the clusterer does not
obviously help: the ambiguity belongs to the column.

## Experiment: bar whatever column pair keeps winning

Accumulate credit per column pair as findings are produced — each redescription
adds its Jaccard to every pairing of a left-side column with a right-side one.
When a pair holds the lead for `explore_patience` consecutive steps, bar it and
carry on. Nothing decides whether a pair is redundant or informative; the rule
only refuses to let one pair keep winning.

Teeth, unpartitioned, knowing nothing about any column:

| patience | findings | best | median | most-used column | top-3 share | distinct column pairs | barred |
|---|---|---|---|---|---|---|---|
| off | 447 | 1.000 | 0.814 | 137× | 18% | 401 | 0 |
| 50 | 444 | 1.000 | 0.809 | 114× | 15% | 404 | 4 |
| 20 | 439 | 1.000 | 0.795 | 107× | 15% | 407 | 14 |
| 10 | 423 | 1.000 | 0.765 | 118× | 15% | 415 | 29 |
| 5 | 395 | 0.942 | 0.730 | 96× | 14% | 419 | 59 |

Concentration falls monotonically, coverage rises, median Jaccard is paid out in
exchange. There is no threshold to tune, only patience.

What it bars is sensible unprompted. At patience 20: `MEAN_HYP_1` with
`MEAN_HYP_3`, `MEAN_FCT_CM` with `MEAN_FCT_OT`, `bio10_TMeanWarmQuarter` with
`bio5_TMaxWarmM` — columns measuring the same thing, identified from their
dominance in the output.

At patience 5 the best score falls from 1.000 to 0.942, because the
compositional identity that held rank 1 is among the barred pairs. Dominance is
a good enough proxy for arithmetic that a dependency detector is not needed to
displace it.

It does not make descriptions separate by instrument, and does not constrain
that: it governs which columns may *face* each other, while separation is about
which may sit *together*.

## Open

Whether separation is the right target at all. It is easy to measure against a
split already known, which is why it was used here, but "the left side is all
dental traits" is not obviously what makes a finding valuable. The coverage
measures above may be the better signal, and they move.

Whether the correlation structure that makes an instrument cohere is the same
structure that makes a redescription uninteresting. They look alike on these
three datasets, all of which pair a small measurement panel against a larger
environmental or outcome panel. A dataset carrying several balanced views — the
handwriting set has six over the same entities — would test it.
