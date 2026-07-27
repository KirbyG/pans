# pans — working agreements

## Docs

- Every `.md` file states how things work, and only that. No roadmap, no
  "next we will", no "for now", no in-progress status — including in
  `README.md`. A doc whose truth expires is worse than no doc.
- Status, sequencing and anything else that rots belong in GitHub issues and
  commit messages, where going stale is expected and visible.
- Ground claims in measured numbers rather than estimates, and say what they
  were measured on — an unlabelled figure cannot be rechecked.

## Code

- `contrib/` holds upstream source quoted verbatim in bug reports and patches.
  It is excluded from ruff for that reason; reformatting it falsifies the
  reports.
- Unit tests stay as pytest and miner internals stay in `src/`. Extended runs
  — long experiments, sweeps, benchmarks — belong in notebooks, where their
  intermediate state can be stepped through rather than inferred from a log.
  Losing coverage to that move is acceptable; losing a unit test to it is not.
