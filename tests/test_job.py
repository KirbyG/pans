"""What the miner does when it was handed a failure instead of work.

Every stage in the chain starts the next one whether or not it succeeded, so
this job runs after a sanitizer that never wrote a spec. `PANS_SPEC` still
holds the job's own definition in that case — some earlier run's table — and
mining it produces findings that are wrong and look entirely valid downstream.
"""

import os
from unittest import mock

from pans import job
from pans.chain import OUTCOME


def environment(**overrides) -> dict[str, str]:
    """A chained invocation: a next job, a project and a region to resolve it."""
    return {
        "PANS_SPEC": "gs://bucket/specs/some-other-run.yaml",
        "PANS_NEXT_JOB": "presenter",
        "PANS_PROJECT": "proj",
        "PANS_REGION": "us-central1",
        "SUBMISSION_ID": "abc-123",
        "PANS_STATUS": "",
        **overrides,
    }


def test_a_miner_started_after_a_failure_does_not_read_its_configured_spec():
    with mock.patch.dict(os.environ, environment(**{OUTCOME: "failed"}), clear=False):
        with mock.patch("pans.warehouse.read_spec") as read_spec:
            with mock.patch("pans.chain.start"):
                code = job.main([])

    assert code == 2
    assert not read_spec.called, "the configured spec describes a table nobody asked about"


def test_it_still_starts_the_next_job_so_the_chain_does_not_end_in_silence():
    with mock.patch.dict(os.environ, environment(**{OUTCOME: "failed"}), clear=False):
        with mock.patch("pans.chain.start") as start:
            job.main([])

    following, carried = start.call_args.args
    assert following == "presenter"
    assert carried[OUTCOME] == "failed", "the next stage is presenting a failure, not findings"
    assert carried["SUBMISSION_ID"] == "abc-123"


def test_the_record_of_the_failure_travels_on_rather_than_being_restated():
    upstream = "gs://findings/jobs/abc-123/findings.jsonl.status.json"

    with mock.patch.dict(
        os.environ, environment(**{OUTCOME: "failed", "PANS_STATUS": upstream}), clear=False
    ):
        with mock.patch("pans.chain.start") as start:
            job.main([])

    assert start.call_args.args[1]["PANS_STATUS"] == upstream


def test_a_spec_named_on_the_command_line_is_a_person_asking_not_a_hand_off():
    with mock.patch.dict(os.environ, environment(**{OUTCOME: "failed"}), clear=False):
        with mock.patch("pans.warehouse.read_spec", side_effect=OSError("no such file")) as read:
            with mock.patch("pans.chain.start"):
                job.main(["asked-for.yaml"])

    assert read.call_args.args[0] == "asked-for.yaml", "an explicit spec is not overridden"


def test_a_spec_that_cannot_be_read_hands_on_the_failure_too():
    with mock.patch.dict(os.environ, environment(), clear=False):
        with mock.patch("pans.warehouse.read_spec", side_effect=OSError("no such object")):
            with mock.patch("pans.chain.start") as start:
                code = job.main([])

    assert code == 2
    assert start.call_args.args[1][OUTCOME] == "failed"


def test_declining_with_nothing_to_hand_off_to_is_not_an_error_in_itself():
    with mock.patch.dict(
        os.environ, environment(**{OUTCOME: "failed", "PANS_NEXT_JOB": ""}), clear=False
    ):
        assert job.main([]) == 2
