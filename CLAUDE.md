# pans — working agreements

## Docs

- Write docs to be future-proof: state how things work, not what is planned,
  in progress, or currently undecided. No roadmap references, no "next we
  will", no "for now". A doc whose truth expires is worse than no doc.
- Keep status and sequencing in `README.md` and commit messages, where it is
  expected to go stale, not in `docs/`.
- Ground claims in measured numbers rather than estimates, and say what they
  were measured on — an unlabelled figure cannot be rechecked.

## Code

- `contrib/` holds upstream source quoted verbatim in bug reports and patches.
  It is excluded from ruff for that reason; reformatting it falsifies the
  reports.
