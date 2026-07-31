"""What the miner does when it was handed a failure instead of work.

Every stage in the chain starts the next one whether or not it succeeded, so
this job runs after a sanitizer that never wrote a spec. `PANS_SPEC` still
holds the job's own definition in that case — some earlier run's table — and
mining it produces findings that are wrong and look entirely valid downstream.
"""

import os
from unittest import mock

from pans import index, job
from pans.chain import OUTCOME

RUN = "492c1d00-bee3-4690-9573-8c13316dd3db"
TABLE = "spile-372020.uploads.sub_492c1d00bee3469095738c13316dd3db"
RECORD = {
    "finding_id": "006399b3b3d21550",
    "claim_id": "cbeb2e5e5ce8016b",
    "rank": 1,
    "jaccard": 1.0,
    "support": 42,
    "redundancy_group": "006399b3b3d21550",
    "redundancy_group_size": 1,
    "left_sql": "`NumberofProtons` <= 42.0",
    "left_columns": ["NumberofProtons"],
    "right_sql": "`SpecificHeat` >= 0.248",
    "right_columns": ["SpecificHeat"],
    "both": 42,
    "left_only": 0,
    "right_only": 0,
    "neither": 76,
    "attribute_disjoint": True,
    "source": TABLE,
}
STATUS = {
    "source": TABLE,
    "outcome": "succeeded",
    "rows": 118,
    "findings": 1,
    "written": f"gs://spile-pans-findings/jobs/{RUN}/findings.jsonl",
    "resolved_parameters": {"min_support": "0.02", "redundancy_threshold": "0.9"},
}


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


class Spec:
    destination = f"gs://spile-pans-findings/jobs/{RUN}/findings.jsonl"

    def status_destination(self):
        return f"{self.destination}.status.json"


class FrozenDatetime:
    @classmethod
    def now(cls, tz):
        return cls()

    def isoformat(self):
        return "2026-07-31T12:34:56+00:00"


def test_finished_run_appends_the_same_rows_rows_for_builds(monkeypatch):
    captured = {}

    def write(rows, findings, replace=False):
        captured["rows"] = rows
        captured["findings"] = findings
        captured["replace"] = replace

    monkeypatch.setattr("pans.warehouse.write_status", lambda location, record: location)
    monkeypatch.setattr(index, "write", write)
    monkeypatch.setattr(job, "datetime", FrozenDatetime)
    with mock.patch.dict(os.environ, {"PANS_NEXT_JOB": ""}, clear=False):
        job._finish(Spec(), {**STATUS, "_finding_records": [RECORD]})

    expected_run, expected_findings = index.rows_for(
        RUN, {**STATUS, "indexed_at": "2026-07-31T12:34:56+00:00"}, [RECORD]
    )
    assert captured == {
        "rows": [expected_run],
        "findings": expected_findings,
        "replace": False,
    }


def test_index_append_failure_does_not_change_the_run_outcome(monkeypatch, capsys):
    record = {**STATUS, "outcome": "succeeded", "_finding_records": [RECORD]}

    monkeypatch.setattr("pans.warehouse.write_status", lambda location, status: location)
    monkeypatch.setattr(index, "write", mock.Mock(side_effect=RuntimeError("index unavailable")))
    with mock.patch.dict(os.environ, {"PANS_NEXT_JOB": ""}, clear=False):
        job._finish(Spec(), record)

    assert record["outcome"] == "succeeded"
    assert "could not append index rows: index unavailable" in capsys.readouterr().err


def test_status_write_does_not_include_index_bookkeeping(monkeypatch):
    written = {}

    def write_status(location, status):
        written.update(status)
        return location

    monkeypatch.setattr("pans.warehouse.write_status", write_status)
    monkeypatch.setattr(index, "write", lambda rows, findings, replace=False: {})
    with mock.patch.dict(os.environ, {"PANS_NEXT_JOB": ""}, clear=False):
        job._finish(Spec(), {**STATUS, "_finding_records": [RECORD]})

    assert "_finding_records" not in written
