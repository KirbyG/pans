"""Run a mining job from a spec.

A run takes minutes to hours, so there is no synchronous path: the job reads a
spec, mines, writes findings to the destination the spec names, and exits.

    PANS_SPEC       path to a job spec, `gs://bucket/spec.yaml` or a local file
    PANS_NEXT_JOB   Cloud Run Job to start on the way out, success or failure
    PANS_PROJECT    project for a bare PANS_NEXT_JOB name
    PANS_REGION     region for a bare PANS_NEXT_JOB name

The spec carries everything else. See `pans.spec` for its shape, and
`docs/architecture.md` for why the surface is job-shaped. `pans.check` resolves
the same spec against the same table without mining, which takes seconds.

Every outcome writes a terminal record and, if a next job is named, starts it.
A run that fails writes no findings, and a chain with nothing between its links
has nothing to notice that — so the record and the hand-off both happen in a
`finally` rather than on the success path.
"""

import json
import os
import sys
import time
import traceback


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    location = argv[0] if argv else os.environ.get("PANS_SPEC", "")
    if not location:
        print("usage: pans.job <spec.yaml>, or set PANS_SPEC", file=sys.stderr)
        return 2

    from pans.spec import JobSpec, SpecError
    from pans.warehouse import check_destination, read_spec

    # The destination is checked before the run, not at the write that ends it:
    # by then the findings a typo would refuse are hours old and unrepeatable.
    try:
        spec = JobSpec.parse(read_spec(location))
        check_destination(spec.destination)
    except (SpecError, ValueError, OSError) as error:
        # No spec means no status location and no idea what to hand off to.
        print(f"spec error: {error}", file=sys.stderr)
        return 2

    record = {
        "spec": location,
        "source": spec.source,
        "destination": spec.destination,
        "outcome": "failed",
        "submission_id": os.environ.get("SUBMISSION_ID", ""),
    }
    started = time.monotonic()
    try:
        code = _run(spec, record)
    except Exception as error:  # noqa: BLE001 - the record is the reason this is caught
        record["error"] = f"{type(error).__name__}: {error}"
        traceback.print_exc()
        code = 1
    finally:
        record["elapsed_seconds"] = round(time.monotonic() - started, 1)
        _finish(spec, record)
    return code


def _run(spec, record: dict) -> int:
    from pans.search import GreedyMiner
    from pans.spec import SpecError, describe
    from pans.warehouse import as_records, read_columns, write_records

    columns, schema = read_columns(spec.source, read_as=spec.read_as)
    record["rows"] = schema.rows

    try:
        left, right = spec.resolve(schema.mineable, schema.dropped)
        key = spec.resolve_key(schema.key_candidates(), [*schema.numeric, *schema.non_numeric])
    except SpecError as error:
        record["error"] = f"spec does not fit the table: {error}"
        print(record["error"], file=sys.stderr)
        return 2

    record.update(
        {
            "left_columns": left,
            "right_columns": right,
            "key": key,
            "unassigned_columns": spec.unassigned(schema.mineable),
        }
    )
    print(describe(spec, left, right, schema.mineable), flush=True)
    print(f"key column: {key or '* (none identified)'}", flush=True)

    miner = GreedyMiner.from_arrays(columns)
    found = miner.mine(left, right, spec.parameters)
    resolved = miner.resolved_parameters()
    written = write_records(spec.destination, as_records(found, spec.source, resolved, key))

    record.update(
        {
            "outcome": "succeeded",
            "findings": len(found),
            "written": written,
            "resolved_parameters": dict(resolved),
        }
    )
    summary = {"source": spec.source, "resolved_parameters": dict(resolved)}
    print(json.dumps(summary, sort_keys=True))
    print(f"{len(found)} redescriptions -> {written}")
    return 0


def _finish(spec, record: dict) -> None:
    """Write the record and start the next job. Neither may abort the other.

    A failure here is reported and swallowed: the run itself has already
    happened, and turning a bookkeeping error into a nonzero exit would make a
    successful mine look like a failed one.
    """
    from pans.warehouse import write_status

    where = spec.status_destination()
    if where:
        try:
            write_status(where, record)
            print(f"status -> {where}")
        except Exception as error:  # noqa: BLE001
            print(f"could not write status to {where}: {error}", file=sys.stderr)

    following = os.environ.get("PANS_NEXT_JOB", "")
    if not following:
        return
    from pans.chain import carried_environment, start

    try:
        operation = start(following, carried_environment({"PANS_STATUS": where}))
        print(f"started {following} ({operation})")
    except Exception as error:  # noqa: BLE001
        print(f"could not start {following}: {error}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
