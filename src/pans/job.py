"""Run a mining job from a spec.

A run takes minutes to hours, so there is no synchronous path: the job reads a
spec, mines, writes findings to the destination the spec names, and exits.

    PANS_SPEC       path to a job spec, `gs://bucket/spec.yaml` or a local file
    PANS_NEXT_JOB   Cloud Run Job to start on the way out, success or failure
    PANS_PROJECT    project for a bare PANS_NEXT_JOB name
    PANS_REGION     region for a bare PANS_NEXT_JOB name
    PANS_UPSTREAM_OUTCOME  how the stage before this one went, when there was one
    PANS_STATUS     that stage's terminal record, passed on when this job declines

The spec carries everything else. See `pans.spec` for its shape, and
`docs/architecture.md` for why the surface is job-shaped. `pans.check` resolves
the same spec against the same table without mining, which takes seconds.

Every outcome writes a terminal record and, if a next job is named, starts it.
A run that fails writes no findings, and a chain with nothing between its links
has nothing to notice that — so the record and the hand-off both happen in a
`finally` rather than on the success path.

The same is true in reverse: this job is started whether or not the stage
before it succeeded, so before mining anything it asks whether it was given
work or handed a failure to carry. `PANS_SPEC` cannot answer that — it holds
the job's own definition when no override arrived — so the outcome is asked
instead, and a mine is declined rather than run against the wrong table.
"""

import json
import os
import sys
import time
import traceback
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    location = argv[0] if argv else os.environ.get("PANS_SPEC", "")  # DENV

    from pans.chain import upstream_failed, upstream_outcome

    if not argv and upstream_failed():
        # Whatever is in PANS_SPEC did not come from the stage that just failed,
        # so it describes some other table — and findings against the wrong
        # table are indistinguishable from real ones once they are downstream.
        # A spec named on the command line is a person asking, not a hand-off.
        return _decline(f"the stage before this one {upstream_outcome()}")

    if not location:
        print("usage: pans.job <spec.yaml>, or set PANS_SPEC", file=sys.stderr)
        return _decline("no spec was passed and none is configured")

    from pans.spec import JobSpec, SpecError
    from pans.warehouse import check_destination, read_spec

    # The destination is checked before the run, not at the write that ends it:
    # by then the findings a typo would refuse are hours old and unrepeatable.
    try:
        spec = JobSpec.parse(read_spec(location))
        check_destination(spec.destination)
    except (SpecError, ValueError, OSError) as error:
        # No spec means no status location of this job's own to write to, so
        # the refusal itself is what gets handed on.
        print(f"spec error: {error}", file=sys.stderr)
        return _decline(f"the spec at {location} could not be read")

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

    if os.getenv("SPILE_ALPHA") == "dev":  # DENV
        from pans.alpha import check_width  # DENV

        check_width(len(schema.mineable))  # DENV
    miner = GreedyMiner.from_arrays(columns)
    found = miner.mine(left, right, spec.parameters)
    resolved = miner.resolved_parameters()
    records = as_records(found, spec.source, resolved, key)
    written = write_records(spec.destination, records)

    record.update(
        {
            "outcome": "succeeded",
            "findings": len(found),
            "written": written,
            "resolved_parameters": dict(resolved),
            "_finding_records": records,
        }
    )
    summary = {"source": spec.source, "resolved_parameters": dict(resolved)}
    print(json.dumps(summary, sort_keys=True))
    print(f"{len(found)} redescriptions -> {written}")
    return 0


def _decline(reason: str) -> int:
    """Mine nothing, and say so to the next job rather than stopping the chain.

    Declining is only half the job: a chain with nothing between its links
    produces silence when a link stops, and silence reaches the customer as a
    run that never ended. So the next stage is started anyway, told the
    upstream failed, and given the record of *that* failure if one travelled
    this far — it says what actually went wrong, which is worth more downstream
    than this job restating that it had nothing to do.
    """
    print(f"not mining: {reason}", file=sys.stderr)

    if os.getenv("SPILE_ALPHA") == "dev":  # DENV
        from pans.alpha import complete  # DENV

        complete({"outcome": "failed"})  # DENV
        return 2
    following = os.environ.get("PANS_NEXT_JOB", "")  # DENV
    if not following:
        return 2

    from pans.chain import carried_environment, start

    status = os.environ.get("PANS_STATUS", "")
    try:
        carried = carried_environment({"PANS_STATUS": status} if status else {}, outcome="failed")
        print(f"started {following} ({start(following, carried)})")
    except Exception as error:  # noqa: BLE001 - the exit code already says this failed
        print(f"could not start {following}: {error}", file=sys.stderr)
    return 2


def _finish(spec, record: dict) -> None:
    """Write the record and start the next job. Neither may abort the other.

    A failure here is reported and swallowed: the run itself has already
    happened, and turning a bookkeeping error into a nonzero exit would make a
    successful mine look like a failed one.
    """
    from pans.warehouse import write_status

    where = spec.status_destination()
    status = _public_record(record)
    if where:
        try:
            write_status(where, status)
            print(f"status -> {where}")
            if _write_standard_index():
                _append_index(spec, status, record.get("_finding_records") or [])
        except Exception as error:  # noqa: BLE001
            print(f"could not write status to {where}: {error}", file=sys.stderr)

    if os.getenv("SPILE_ALPHA") == "dev":  # DENV
        from pans.alpha import complete  # DENV

        complete(record)  # DENV
        return
    following = os.environ.get("PANS_NEXT_JOB", "")  # DENV
    if not following:
        return
    from pans.chain import carried_environment, start

    try:
        # An empty override is not the same as no override: a destination with
        # no status sibling has nothing to point the next stage at.
        carried = carried_environment(
            {"PANS_STATUS": where} if where else {}, outcome=record["outcome"]
        )
        operation = start(following, carried)
        print(f"started {following} ({operation})")
    except Exception as error:  # noqa: BLE001
        print(f"could not start {following}: {error}", file=sys.stderr)


def _write_standard_index():
    return (
        os.getenv("SPILE_ALPHA") != "dev"  # DENV
        and os.environ.get("PANS_WRITE_INDEX", "true").lower() == "true"
    )


def _public_record(record: Mapping) -> dict:
    """The terminal status record, without process-local bookkeeping."""
    return {key: value for key, value in record.items() if not str(key).startswith("_")}


def _append_index(spec, status: Mapping, records: Sequence[Mapping]) -> None:
    """Append this run to the derived index, without making the run depend on it."""
    from pans import index
    from pans.warehouse import GCS

    location = GCS.match(spec.destination)
    run = index.RUN_FROM_PREFIX.search(location.group(2)) if location else None
    if not run:
        return

    try:
        indexed_at = datetime.now(UTC).isoformat()
        row, findings = index.rows_for(run.group(1), {**status, "indexed_at": indexed_at}, records)
        index.write([row], findings, replace=False)
        print(f"index -> {index.RUNS_TABLE}, {index.FINDINGS_TABLE}")
    except Exception as error:  # noqa: BLE001
        print(f"could not append index rows: {error}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
