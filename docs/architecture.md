# Service architecture

The shape of a service that mines redescriptions, and the two boundaries that
determine whether the engine behind it can be replaced.

## A mining run is a job, not a request

On 28,886 entities with 30 mineable variables, a run takes about twenty
minutes. That single fact settles most of the design: there is no synchronous
path, no request/response API, and no request timeout long enough to hide it.

The outer surface is therefore job-shaped — submit, poll, collect — and every
component sizing follows from a unit of work measured in tens of minutes rather
than milliseconds.

It also means the expensive operations are batch-shaped in a way that suits
fan-out: a permutation-based validation of P re-runs is P independent jobs with
no communication, which is the same primitive as one job, invoked more times.

## Three planes

**Data.** Tables live in the warehouse. A job names a table, a view assignment
over its columns, and the parameters. Column extraction, derived features and
joins happen here, because they need the whole table.

**Mining.** Prepared views go to an engine; redescriptions come back. Everything
in this plane is in memory — extents are bit masks and a search evaluates them
by the thousand, so nothing in the search loop can be a query.

**Delivery.** Findings leave as executable SQL against the source schema, with
the statistics that qualify them: Jaccard, support, the contingency table, a
p-value. Nothing interpretive.

## The inner surface

The boundary between our code and whatever performs the search:

```
mine(views, parameters) -> [Redescription]
```

- **Views** — prepared columns per side, plus entity identity. Named columns,
  not positions.
- **Parameters** — the search constraints that mean something to any engine:
  minimum support, maximum variables per side, whether negation is admitted.
- **Redescription** — a description per side, the extents they select, and the
  contingency between them.

### The currency is our own representation

Descriptions cross this boundary as structured predicates over named columns,
never as an engine's query strings. An interface that speaks one engine's
dialect is that engine's interface wearing a different name, and substituting
the engine then means rewriting everything above it.

The translation cost is real but bounded, and half of it is a parser for the
external dialect — which is the same parser that validates agreement against
that engine's published results, so it earns its keep twice.

### Positional numbering is the fragile part

External engines commonly index variables positionally over the *mineable*
columns of a view, which is narrower than the columns present: identifiers are
excluded, disabled columns are excluded, and coordinate columns are excluded
despite being numeric.

An adapter must derive that mapping from **the same column selection that
produced the engine's input**, and carry it alongside the results. Re-deriving
it independently at parse time is how findings get silently attributed to the
wrong variables — the failure is invisible, because the output stays
syntactically valid and the numbers stay plausible.

## Engine-specific parameters do not generalize

Some parameters are search constraints any engine could honour. Others are
internals of one algorithm — bucketing limits, aggregation widths, candidate
queue sizes — that have no meaning outside it.

Pretending otherwise produces a lowest-common-denominator interface that either
leaks one engine's internals into the general contract or silently drops
settings that change results. Name the general parameters; pass engine-specific
ones through opaquely, and record them.

## Record resolved parameters, never supplied ones

A job's reproducibility record must contain every parameter the engine actually
used, including defaults the caller never set.

This is not a hypothetical. A run configured from a published parameter file
returned a quarter of the published findings, with the same structural shape and
roughly a uniform factor fewer results at every complexity level. The cause was
a candidate-queue limit the parameter file never mentioned, whose default
differed from the one in force when the published results were produced. Nothing
in the supplied configuration recorded it, and nothing in the output announced
it.

A record of what was *supplied* would not have caught this. A record of what was
*resolved* would have shown the difference immediately.

The same applies to engine version. Output schemas drift between releases —
column names and column counts both — so results must be parsed by header name
rather than position, and the version that produced them stored beside them.

## What a job records

Enough to re-run it and get the same answer, and to explain a difference if it
does not:

- the data snapshot, identified rather than copied;
- the view assignment, as named columns;
- resolved parameters, including defaults;
- engine identity and version;
- the random seed, where the search uses one.

Without the seed and stable tie-breaking, a job disagrees with itself, and every
comparison against it — across versions, across engines, against a permuted null
— loses its meaning.

## The outer surface stops at SQL

Findings leave as SQL plus statistics. Prose, caveats, deduplication and
ranking by interestingness belong to consumers, and keeping them outside is what
allows a consumer to be a program rather than a person.

The boundary is also a safety property. Anything enforceable mechanically —
support floors, significance thresholds, redundancy by extent overlap — belongs
inside the service, below any interpretive layer, where it cannot be reasoned
away by something generating explanations.
