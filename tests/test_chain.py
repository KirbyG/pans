import json
import os
from unittest import mock

import pytest

from pans.chain import CARRIED, OUTCOME, carried_environment, start, upstream_failed
from pans.spec import JobSpec
from pans.warehouse import write_status

MINIMAL = """
source: proj.data.communities
destination: gs://bucket/out.jsonl
views:
  left:  {prefix: "census_"}
  right: {prefix: "crime_"}
"""


def test_a_bucket_destination_gets_a_status_sibling_by_default():
    spec = JobSpec.parse(MINIMAL)

    assert spec.status_destination() == "gs://bucket/out.jsonl.status.json"


def test_an_explicit_status_location_wins():
    spec = JobSpec.parse(MINIMAL + "status: gs://other/run.json\n")

    assert spec.status_destination() == "gs://other/run.json"


def test_a_table_destination_has_no_sibling_and_says_so():
    spec = JobSpec.parse(MINIMAL.replace("gs://bucket/out.jsonl", "proj.data.findings"))

    assert spec.status_destination() == "", "a table has no natural sibling; the spec must say"


def test_a_status_record_round_trips_through_a_local_path(tmp_path):
    where = str(tmp_path / "nested" / "run.status.json")
    write_status(where, {"outcome": "failed", "error": "boom"})

    assert json.loads(open(where).read()) == {"outcome": "failed", "error": "boom"}


def test_a_record_holding_unserialisable_values_still_writes(tmp_path):
    where = str(tmp_path / "run.json")
    write_status(where, {"outcome": "succeeded", "when": object()})

    assert json.loads(open(where).read())["outcome"] == "succeeded", "bookkeeping must not raise"


def test_the_submission_travels_down_the_chain():
    with mock.patch.dict(os.environ, {"SUBMISSION_ID": "abc-123"}, clear=False):
        assert carried_environment(outcome="succeeded")["SUBMISSION_ID"] == "abc-123"


def test_carried_variables_that_are_unset_are_not_passed_as_empty():
    with mock.patch.dict(os.environ, {name: "" for name in CARRIED}, clear=False):
        carried = carried_environment(outcome="succeeded")

    assert carried == {OUTCOME: "succeeded"}, "an empty override is not the same as no override"


def test_the_caller_can_add_to_what_is_carried():
    with mock.patch.dict(os.environ, {"SUBMISSION_ID": "abc"}, clear=False):
        assert carried_environment({"PANS_STATUS": "gs://b/o.json"}, outcome="succeeded") == {
            "SUBMISSION_ID": "abc",
            "PANS_STATUS": "gs://b/o.json",
            OUTCOME: "succeeded",
        }


def test_every_hand_off_says_how_the_stage_before_it_went():
    with mock.patch.dict(os.environ, {name: "" for name in CARRIED}, clear=False):
        assert carried_environment(outcome="failed")[OUTCOME] == "failed"


def test_the_outcome_is_not_something_the_caller_can_talk_over():
    with mock.patch.dict(os.environ, {name: "" for name in CARRIED}, clear=False):
        carried = carried_environment({OUTCOME: "succeeded"}, outcome="failed")

    assert carried[OUTCOME] == "failed", "the stage reporting is the stage that knows"


def test_the_outcome_of_the_stage_before_does_not_travel_two_links():
    """Inherited from the environment, it would outlive the stage that set it."""
    with mock.patch.dict(os.environ, {OUTCOME: "failed"}, clear=False):
        assert carried_environment(outcome="succeeded")[OUTCOME] == "succeeded"


def test_a_job_nobody_handed_off_to_has_no_failure_to_report():
    with mock.patch.dict(os.environ, {OUTCOME: ""}, clear=False):
        assert upstream_failed() is False, "run by hand is not run after a failure"


def test_a_succeeded_upstream_is_not_a_failure():
    with mock.patch.dict(os.environ, {OUTCOME: "succeeded"}, clear=False):
        assert upstream_failed() is False


def test_any_outcome_that_is_not_success_is_a_failure():
    for outcome in ("failed", "declined", "cancelled"):
        with mock.patch.dict(os.environ, {OUTCOME: outcome}, clear=False):
            assert upstream_failed() is True, outcome


def test_a_bare_job_name_is_qualified_from_the_environment():
    client = mock.MagicMock()
    client.run_job.return_value.operation.name = "operations/1"

    with mock.patch.dict(
        os.environ, {"PANS_PROJECT": "proj", "PANS_REGION": "us-central1"}, clear=False
    ):
        start("presenter", {"SUBMISSION_ID": "abc"}, client=client)

    request = client.run_job.call_args.kwargs["request"]
    assert request.name == "projects/proj/locations/us-central1/jobs/presenter"


def test_a_full_path_is_passed_through_untouched():
    client = mock.MagicMock()
    client.run_job.return_value.operation.name = "operations/1"
    full = "projects/other/locations/europe-west1/jobs/egress"

    start(full, {}, client=client)

    assert client.run_job.call_args.kwargs["request"].name == full


def test_a_bare_name_without_project_or_region_says_which_is_missing():
    with mock.patch.dict(os.environ, {"PANS_PROJECT": "", "PANS_REGION": ""}, clear=False):
        with pytest.raises(RuntimeError, match="PANS_PROJECT and PANS_REGION"):
            start("presenter", {}, client=mock.MagicMock())


def test_the_environment_reaches_the_next_job():
    client = mock.MagicMock()
    client.run_job.return_value.operation.name = "operations/1"

    start(
        "projects/p/locations/r/jobs/j",
        {"SUBMISSION_ID": "abc", "PANS_STATUS": "gs://b/o"},
        client=client,
    )

    override = client.run_job.call_args.kwargs["request"].overrides.container_overrides[0]
    assert {v.name: v.value for v in override.env} == {
        "SUBMISSION_ID": "abc",
        "PANS_STATUS": "gs://b/o",
    }
