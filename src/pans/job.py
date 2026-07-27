"""Run a mining job from a spec.

A run takes minutes to hours, so there is no synchronous path: the job reads a
spec, mines, writes findings to the destination the spec names, and exits.

    PANS_SPEC   path to a job spec, `gs://bucket/spec.yaml` or a local file

The spec carries everything else. See `pans.spec` for its shape, and
`docs/architecture.md` for why the surface is job-shaped. `pans.check` resolves
the same spec against the same table without mining, which takes seconds.
"""

import json
import os
import sys
import time


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    location = argv[0] if argv else os.environ.get("PANS_SPEC", "")
    if not location:
        print("usage: pans.job <spec.yaml>, or set PANS_SPEC", file=sys.stderr)
        return 2

    from pans.search import GreedyMiner
    from pans.spec import JobSpec, SpecError, describe
    from pans.warehouse import as_records, check_destination, read_columns, read_spec, write_records

    # The destination is checked before the run, not at the write that ends it:
    # by then the findings a typo would refuse are hours old and unrepeatable.
    try:
        spec = JobSpec.parse(read_spec(location))
        check_destination(spec.destination)
    except (SpecError, ValueError, OSError) as error:
        print(f"spec error: {error}", file=sys.stderr)
        return 2

    started = time.monotonic()
    columns, schema = read_columns(spec.source, read_as=spec.read_as)

    try:
        left, right = spec.resolve(schema.mineable, schema.dropped)
        key = spec.resolve_key(schema.key_candidates(), [*schema.numeric, *schema.non_numeric])
    except SpecError as error:
        print(f"spec does not fit the table: {error}", file=sys.stderr)
        return 2

    print(describe(spec, left, right, schema.mineable), flush=True)
    print(f"key column: {key or '* (none identified)'}", flush=True)

    miner = GreedyMiner.from_arrays(columns)
    found = miner.mine(left, right, spec.parameters)
    elapsed = time.monotonic() - started

    resolved = {**miner.resolved_parameters(), "elapsed_seconds": f"{elapsed:.1f}"}
    written = write_records(spec.destination, as_records(found, spec.source, resolved, key))

    print(json.dumps({"source": spec.source, "resolved_parameters": resolved}, sort_keys=True))
    print(f"{len(found)} redescriptions in {elapsed:.0f}s -> {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
