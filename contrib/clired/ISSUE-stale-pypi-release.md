# Draft issue for gitlab.inria.fr/egalbrun/siren

**Title:** PyPI `python-clired` 6.0.8 predates the `result_rep` path fix — output
files are written outside the requested directory

---

`python-clired` 6.0.8, the current release on PyPI, builds the output path by
string concatenation rather than path joining. The result is that `--result_rep`
silently writes files *next to* the requested directory instead of inside it,
unless the value happens to end in a separator.

This is already fixed in current git HEAD. The report is that the fix has not
been released, so anyone installing from PyPI hits it.

## Reproduce

```bash
pip install python-clired==6.0.8
mkdir results
exec_clired mine --LHS_data left.csv --RHS_data right.csv \
    --result_rep results --out_base out_
```

Observed — `results/` is empty, and the output lands beside it:

```
results/            <- empty
resultsout_.queries
resultsout_-.txt
```

| `--result_rep` | resulting path | |
|---|---|---|
| `results` | `resultsout_.queries` | wrong |
| `/abs/path/results` | `/abs/path/resultsout_.queries` | wrong |
| `results/` | `results/out_.queries` | correct |

The trailing separator is load-bearing, which is easy to miss because the
default value `__TMP_DIR__` expands via `os.path.join(tmp_dir, "")` and so always
carries one.

## Cause

Released 6.0.8, `blocks/mine/classPackage.py:600`:

```python
queries_basic = params["result_rep"]+params["out_base"]+params.get("ext_queries", ".queries")
```

Current HEAD, `blocks/mine/classPackage.py:642`:

```python
queries_basic = os.path.join(params["result_rep"], params["out_base"]+params.get("ext_queries", ".queries"))
```

HEAD is correct. No code change is being requested — this is a request to cut a
release so the fix reaches PyPI users.

## Note

A separate merge request fixes the `exec_clired` console-script entry point,
which is broken at HEAD as well as in 6.0.8. That one does need a code change.
Worth releasing together.

Reproduced on macOS 15, Python 3.12, `python-clired` 6.0.8.
