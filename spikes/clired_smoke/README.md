# clired smoke test

Confirms `python-clired` (the CLI companion to Siren, carrying ReReMi) installs
and recovers a known redescription. This is milestone 1 step 1: the baseline is
also our correctness oracle, so it has to work before anything else matters.

## Run

```bash
uv venv --python 3.12 .venv
uv pip install --python ./.venv/bin/python python-clired
./.venv/bin/python gen.py
PYTHONWARNINGS=ignore ./.venv/bin/python -m blocks.mine.exec_clired mine \
    --LHS_data left.csv --RHS_data right.csv --out_base out_
```

## What it proves

`gen.py` builds two views over 500 entities. A hidden group of 200 drives `L0`
in the left view and `R0` in the right, each with 5% flip noise; the other four
columns per view are pure noise. So exactly one redescription exists, and its
Jaccard is computable in advance — 0.823.

clired returns exactly that and nothing else:

```
rid  query_LHS  query_RHS  acc    pval   card_Exo  card_Eox  card_Exx  card_Eoo
r0   v0         v0         0.823  0.000  20        22        195       263
```

Contingency reconciles: 195+20 = 215 = |L0|, 195+22 = 217 = |R0|, total 500.
All eight noise columns correctly rejected. Runs in ~3ms.

## Gotchas found in 6.0.8

**The `exec_clired` console script is broken.** It does
`from blocks.mine.exec_clired import main`, but that module defines `do_task`
and has no `main`. Invoke the module directly with `python -m` instead. Worth an
upstream issue.

**Output goes to a temp directory** unless you say otherwise — `--out_base` sets
only a basename. The run prints the resolved paths; grab them from there, or set
`--data_rep` to pin the directory.

**Python 3.12 emits a wall of `SyntaxWarning`** for invalid escape sequences in
the package's regexes. Cosmetic; `PYTHONWARNINGS=ignore` silences it.

**No datasets ship with the package.** The published benchmarks have to be
sourced separately.
