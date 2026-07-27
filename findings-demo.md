# What the miner found, unprompted

**Input:** one table. 28,886 geographic sites. 30 numeric columns — 11 describing
the teeth of the mammal community living there, 19 describing the climate.

**No hypothesis, no target variable, no domain knowledge.** The instruction was
"find pairs of conditions that select the same sites."

**Runtime:** 4 seconds. The reference research tool takes 20 minutes on the same
data.

**Output:** executable SQL. Every finding below runs directly against the source
table and returns the rows it claims.

---

## It rediscovered the relationship the field is built on

The premise of ecometrics is that the teeth of a mammal community record the
climate it lives in — you can read past climates off fossil teeth. The miner was
never told this. It found it.

### Tooth wear patterns ↔ seasonal climates

> **85% overlap** · 11,452 of 28,886 sites · disagrees on 763 + 1,276

```sql
-- teeth
(MEAN_HYP:1 BETWEEN 0.667 AND 0.857 OR MEAN_FCT_AL <= 0.0)
  AND MEAN_FCT_OL >= 0.667 AND MEAN_FCT_HOD:1 >= 1.0

-- climate
bio3:TIso <= 38.0 OR bio4:TSeason >= 492.3
```

Low isothermality or high temperature seasonality is the signature of temperate
and continental climates — places with real winters. The tooth profile that goes
with them is distinct enough to identify those sites 85% of the time.

### Acute-lophed teeth ↔ the tropics

> **77% overlap** · 10,913 sites · a single tooth column against three climate ones

```sql
-- teeth
MEAN_FCT_AL >= 0.031

-- climate
bio3:TIso >= 51.0 AND bio15:PSeason BETWEEN 9.0 AND 112.0
```

High isothermality means temperature barely varies across the year — the
tropics. The presence of *any* acute-lophed teeth in the community picks those
sites out on its own. One column of tooth shape against the climate of a
continent.

The same tooth condition appears again against a temperature-framed description
of the same regions:

> **76% overlap** · 10,830 sites

```sql
MEAN_FCT_AL >= 0.031
  ↔  bio1:TMeanY BETWEEN 15.2 AND 27.3 AND bio3:TIso >= 51.0
```

### Crown height and shape ↔ cold

> **76% overlap** · 8,179 sites

```sql
-- teeth
MEAN_FCT_OL >= 0.75 AND MEAN_FCT_HOD:1 >= 1.0
  AND MEAN_FCT_AL <= 0.0 AND MEAN_HYP:2 <= 0.333

-- climate
bio6:TMinColdM <= 4.4 AND bio1:TMeanY <= 12.7
```

Coldest-month minimum under 4.4°C with annual mean under 12.7°C, identified from
tooth shape alone.

---

## Why this is the interesting demo

Nobody wrote these queries. Nobody suspected them. The system was given a table
and returned **statements about that table, in the language the table is already
queried in**, each one verifiable by running it.

That generalises past teeth. The same procedure over a customer table asks: which
different descriptions of our data pick out the same rows — and it answers in
SQL, which every downstream tool already speaks.

---

## What this is not, stated plainly

**These are correlations on one dataset.** They say tooth profiles and climates
co-occur across these sites. They do not establish that one causes the other,
and a domain expert should read them before anyone acts on them.

**The teeth/climate split was supplied.** We told the miner which columns were
teeth and which were climate — that is domain knowledge we injected, not
something it discovered. Without the split it finds plenty of high-scoring
pairs, but none of them separate cleanly into teeth on one side and climate on
the other. Removing the requirement is unsolved, not merely unfinished.

**No significance testing yet.** With this many candidate conditions, some
apparent agreement is expected by chance. Formal error control is designed and
scheduled, not yet applied — so treat these as leads worth checking, not as
established results.

**Overlapping findings are not yet merged.** The acute-loph result appears twice
above under two climate framings of the same regions. The system does not yet
recognise those as one finding.
