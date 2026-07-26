# Upstream contributions to clired

Our baseline and correctness oracle is `python-clired`, the CLI companion to
Siren, implementing ReReMi. Source lives at
<https://gitlab.inria.fr/egalbrun/siren> (GitLab Inria, not GitHub).

Verifying it worked surfaced two defects. Fixing them upstream is cheaper than
carrying workarounds, and the smoke check we wrote to validate the oracle is
worth more to them than to us.

## Merge request — two patches, separable

Apply with `git am` against `gitlab.inria.fr/egalbrun/siren`:

```bash
git am 0001-Fix-broken-exec_clired-console-script-entry-point.patch
git am 0002-Add-end-to-end-smoke-check-for-the-clired-entry-poin.patch
```

**0001** adds the `main()` wrapper that `setup.py` already declares as the
`exec_clired` entry point. Without it every install produces a console script
that dies with `ImportError` on first run. Four lines, matching the convention
in `exec_siren.py`. Broken at HEAD, not just in the release.

**0002** adds a standard-library smoke check under `tools_scripts/`. It plants
exactly one correspondence in synthetic two-view data, shells out to
`exec_clired mine`, and asserts the planted pair comes back at the Jaccard
computed independently from the data. Shelling out is deliberate — it is what
catches packaging regressions like 0001.

They are separate commits because the repo has **no test infrastructure at all**,
so a maintainer may want the four-line fix without adopting a test script.
Submit 0001 alone if so.

## Issue

`ISSUE-stale-pypi-release.md` — PyPI 6.0.8 predates a path-joining fix that is
already correct at HEAD, so released installs write output beside the requested
directory rather than inside it. No code change requested; asks for a release.

## Status

Both drafted and verified locally, **neither submitted**. Submitting needs a
GitLab Inria account.
