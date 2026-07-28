"""Hand off to the next job in a chain.

The pipeline is a chain of Cloud Run Jobs: each does its work, starts the next
one, and exits. Nothing waits on anything, so no container is billed for time
it spends idle, and there is no broker or bucket trigger between the links —
the hand-off is one API call to the job that comes next.

The cost of that shape is that a link which dies takes the rest of the chain
with it, because nothing redelivers. So the hand-off happens on failure too:
the next job is told what happened and decides, rather than the customer
getting silence. `pans.job` calls this from a `finally`.

This module knows nothing about the pipeline's stages. It starts a named job
and passes environment through, which is the whole contract.
"""

import os

# Passed to the next job so a chain can be followed end to end without a broker
# to correlate against. Anything else a stage needs, it reads from the record
# the stage before it wrote.
CARRIED = ("SUBMISSION_ID", "PANS_TRACE_ID")

# What the stage before said about itself. Set on every hand-off, because the
# payload alone cannot tell "I have nothing for you" from "there was nothing to
# hand over": a stage that finds no override in its environment falls back to
# whatever it was defined with, and does work against the wrong thing that
# looks perfectly valid to everything downstream.
OUTCOME = "PANS_UPSTREAM_OUTCOME"
SUCCEEDED = "succeeded"


def carried_environment(extra: dict[str, str] | None = None, *, outcome: str) -> dict[str, str]:
    """The variables that travel down the chain, plus whatever the caller adds.

    `outcome` is what the calling stage is reporting about itself — the same
    word its own terminal record carries. It has no default and cannot be
    overridden by `extra`, because a hand-off that forgets to say how it went
    is the one that costs a wrong answer rather than a missing one.
    """
    inherited = {name: os.environ[name] for name in CARRIED if os.environ.get(name)}
    return {**inherited, **(extra or {}), OUTCOME: outcome}


def upstream_outcome() -> str:
    """What the stage before this one reported, or `""` if nothing did."""
    return os.environ.get(OUTCOME, "")


def upstream_failed() -> bool:
    """Whether this job is here to report someone else's failure.

    Unset means no stage handed off — a job run by hand has no upstream, and
    treating that as a failure would refuse to do the work it was asked for.
    """
    outcome = upstream_outcome()
    return bool(outcome) and outcome != SUCCEEDED


def start(job: str, environment: dict[str, str] | None = None, client=None) -> str:
    """Start `job`, overriding its environment. Returns the operation name.

    `job` is either a bare name, resolved against this job's own project and
    region, or a full `projects/.../locations/.../jobs/...` path.

    Does not wait. The point of the chain is that this process exits once the
    next one is running.
    """
    from google.cloud import run_v2

    client = client or run_v2.JobsClient()
    name = job if job.startswith("projects/") else _qualify(job)
    environment = environment or {}

    request = run_v2.RunJobRequest(
        name=name,
        overrides=run_v2.RunJobRequest.Overrides(
            container_overrides=[
                run_v2.RunJobRequest.Overrides.ContainerOverride(
                    env=[run_v2.EnvVar(name=k, value=v) for k, v in sorted(environment.items())]
                )
            ]
        ),
    )
    operation = client.run_job(request=request)
    return operation.operation.name


def _qualify(job: str) -> str:
    """A bare job name against the project and region this job is running in.

    Cloud Run sets neither in the environment, so they have to be configured.
    Failing here with the missing variable named beats failing inside the API
    client with a malformed resource path.
    """
    project = os.environ.get("PANS_PROJECT") or os.environ.get("GCP_PROJECT_ID")
    region = os.environ.get("PANS_REGION") or os.environ.get("GCP_REGION")
    if not project or not region:
        raise RuntimeError(
            f"cannot resolve job {job!r}: set PANS_PROJECT and PANS_REGION, "
            "or give the full projects/.../locations/.../jobs/... path"
        )
    return f"projects/{project}/locations/{region}/jobs/{job}"
