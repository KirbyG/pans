import json

import pytest

from pans.identity import claim_id_from_sql, finding_id_from_sql, table_fingerprint
from pans.index import (
    FINDINGS_SCHEMA,
    RUNS_SCHEMA,
    finding_rows,
    get_finding,
    get_run,
    list_runs,
    row_names,
    rows_for,
    run_row,
    search,
)

TABLE = "spile-372020.uploads.sub_492c1d00bee3469095738c13316dd3db"
RUN = "492c1d00-bee3-4690-9573-8c13316dd3db"

# One record as a run actually wrote it, from the run named above.
RECORD = {
    "rank": 1,
    "jaccard": 1.0,
    "support": 42,
    "redundancy_group": "006399b3b3d21550",
    "redundancy_group_size": 3,
    "left_sql": "`NumberofProtons` <= 42.0",
    "left_columns": ["NumberofProtons"],
    "right_sql": "`SpecificHeat` >= 0.248",
    "right_columns": ["SpecificHeat"],
    "both": 42,
    "left_only": 0,
    "right_only": 0,
    "neither": 76,
    "attribute_disjoint": True,
    "key": "",
    "source": TABLE,
    "resolved_parameters": {"min_support": "0.02", "engine": "pans.search.GreedyMiner"},
}

STATUS = {
    "source": TABLE,
    "destination": f"gs://spile-pans-findings/jobs/{RUN}/findings.jsonl",
    "outcome": "succeeded",
    "rows": 118,
    "key": "",
    "findings": 1,
    "written": f"gs://spile-pans-findings/jobs/{RUN}/findings.jsonl",
    "elapsed_seconds": 61.4,
    "left_columns": ["NumberofProtons"],
    "right_columns": ["SpecificHeat"],
    "unassigned_columns": ["Density"],
    "resolved_parameters": {
        "engine": "pans.search.GreedyMiner",
        "pans_version": "0.2.7",
        "min_support": "0.02",
        "min_support_entities": "20",
        "min_uncovered": "0.5",
        "redundancy_threshold": "0.9",
        "max_support_entities": "59",
        "coarse_cuts": "48",
    },
}

PRIVATE_TABLE = "spile-372020.uploads.sub_private"
PRIVATE_RUN = "private-run"


class _Job:
    def __init__(self, rows):
        self._rows = rows

    def result(self):
        return self._rows


class _QueryClient:
    def __init__(self, runs, findings):
        self.runs = list(runs)
        self.findings = list(findings)
        self.statements = []

    def query(self, statement, job_config=None):
        self.statements.append(statement)
        parameters = {
            parameter.name: parameter.value for parameter in (job_config.query_parameters or [])
        }
        public_only = "r.public" in statement or "AND public" in statement

        if "FROM `spile-372020.results.runs` r" in statement:
            rows = [run for run in self.runs if not public_only or run.get("public") is True]
            return _Job(
                [
                    {
                        **run,
                        "indexed": sum(
                            1 for finding in self.findings if finding["run"] == run["run"]
                        ),
                    }
                    for run in rows[: parameters["limit"]]
                ]
            )

        if "FROM `spile-372020.results.runs` WHERE" in statement:
            rows = [run for run in self.runs if run["run"] == parameters["run"]]
            if public_only:
                rows = [run for run in rows if run.get("public") is True]
            return _Job(rows)

        joined = []
        for finding in self.findings:
            run = next(run for run in self.runs if run["run"] == finding["run"])
            if public_only and run.get("public") is not True:
                continue
            joined.append(
                {
                    **finding,
                    "key": run.get("key"),
                    "source_rows": run.get("rows"),
                    "table_fingerprint": run.get("table_fingerprint"),
                    "engine": run.get("engine"),
                    "pans_version": run.get("pans_version"),
                    "min_support": run.get("min_support"),
                    "min_support_entities": run.get("min_support_entities"),
                    "min_uncovered": run.get("min_uncovered"),
                    "redundancy_threshold": run.get("redundancy_threshold"),
                    "resolved_parameters": run.get("resolved_parameters"),
                    "also_found_in": [],
                }
            )

        if "f.finding_id = @finding_id" in statement:
            return _Job(
                [row for row in joined if row["finding_id"] == parameters["finding_id"]]
            )

        needle = parameters["needle"]
        rows = [
            row
            for row in joined
            if row["jaccard"] >= parameters["min_jaccard"]
            and row["support"] >= parameters["min_support"]
            and (not parameters["source"] or row["source"] == parameters["source"])
            and (not parameters["run"] or row["run"] == parameters["run"])
            and (
                not needle
                or any(needle in column.lower() for column in row["left_columns"])
                or any(needle in column.lower() for column in row["right_columns"])
                or needle in row["left_sql"].lower()
                or needle in row["right_sql"].lower()
            )
        ]
        return _Job(rows[: parameters["limit"]])


def _indexed_run(run, source, public):
    return {
        "run": run,
        "source": source,
        "rows": 3,
        "public": public,
        "table_fingerprint": table_fingerprint(["patient_id", "age", "marker_a"], 3),
        "key": "",
        "outcome": "succeeded",
        "error": None,
        "findings": 1,
        "written": None,
        "indexed_at": None,
        "elapsed_seconds": None,
        "left_columns": ["patient_id"],
        "right_columns": ["age"],
        "unassigned_columns": ["marker_a"],
        "resolved_parameters": None,
    }


def _indexed_finding(run, source, finding_id="private-finding"):
    return {
        "finding_id": finding_id,
        "claim_id": "claim",
        "run": run,
        "source": source,
        "rank": 1,
        "jaccard": 1.0,
        "support": 3,
        "redundancy_group": None,
        "redundancy_group_size": None,
        "left_only": 0,
        "right_only": 0,
        "both": 3,
        "neither": 0,
        "left_sql": "`patient_id` >= 1",
        "right_sql": "`age` >= 30",
        "left_columns": ["patient_id"],
        "right_columns": ["age"],
        "attribute_disjoint": True,
    }


def test_every_row_key_is_a_column_of_the_schema():
    """A row with a key the schema does not have is a load failure at backfill
    time, which is the expensive place to find out."""
    row, findings = rows_for(RUN, STATUS, [RECORD])
    assert set(row) <= row_names(RUNS_SCHEMA)
    assert set(findings[0]) <= row_names(FINDINGS_SCHEMA)


def test_a_finding_without_an_id_gets_one_from_its_sql():
    """Nothing written before `pans.identity` carries an id, and the whole
    corpus is in that state."""
    (row,) = finding_rows(RUN, [RECORD])
    assert row["finding_id"] == finding_id_from_sql(TABLE, RECORD["left_sql"], RECORD["right_sql"])
    assert row["claim_id"] == claim_id_from_sql(RECORD["left_sql"], RECORD["right_sql"])


def test_an_id_already_on_the_record_is_kept_rather_than_recomputed():
    (row,) = finding_rows(
        RUN, [{**RECORD, "finding_id": "deadbeefdeadbeef", "claim_id": "feedfacefeedface"}]
    )
    assert row["finding_id"] == "deadbeefdeadbeef"
    assert row["claim_id"] == "feedfacefeedface"


def test_a_reserved_word_identifier_is_quoted_in_the_indexed_sql():
    record = {
        **RECORD,
        "left_sql": "Group >= 4.0 AND NumberofProtons <= 86.0",
        "left_columns": ["Group", "NumberofProtons"],
    }
    (row,) = finding_rows(RUN, [record])

    assert row["left_sql"] == "`Group` >= 4.0 AND `NumberofProtons` <= 86.0"


def test_already_quoted_sql_round_trips_unchanged_in_the_index():
    (row,) = finding_rows(RUN, [RECORD])

    assert row["left_sql"] == RECORD["left_sql"]
    assert row["right_sql"] == RECORD["right_sql"]


def test_sql_the_parser_cannot_read_is_indexed_verbatim():
    record = {
        **RECORD,
        "finding_id": "deadbeefdeadbeef",
        "claim_id": "feedfacefeedface",
        "left_sql": "name = 'subaru'",
    }
    (row,) = finding_rows(RUN, [record])

    assert row["left_sql"] == "name = 'subaru'"


def test_sql_repair_keeps_ids_carried_by_the_record():
    record = {
        **RECORD,
        "finding_id": "deadbeefdeadbeef",
        "claim_id": "feedfacefeedface",
        "left_sql": "Group >= 4.0 AND NumberofProtons <= 86.0",
    }
    (row,) = finding_rows(RUN, [record])

    assert row["left_sql"] == "`Group` >= 4.0 AND `NumberofProtons` <= 86.0"
    assert row["finding_id"] == "deadbeefdeadbeef"
    assert row["claim_id"] == "feedfacefeedface"


def test_a_finding_row_carries_the_run_and_the_table_it_was_mined_from():
    (row,) = finding_rows(RUN, [RECORD])
    assert row["run"] == RUN
    assert row["source"] == TABLE


def test_resolved_parameters_are_a_property_of_the_run_not_of_each_finding():
    row, findings = rows_for(RUN, STATUS, [RECORD, RECORD])
    assert "resolved_parameters" not in findings[0]
    assert json.loads(row["resolved_parameters"])["coarse_cuts"] == "48"


def test_the_parameters_that_decide_what_counted_are_lifted_into_columns():
    row = run_row(RUN, STATUS)
    assert row["engine"] == "pans.search.GreedyMiner"
    assert row["pans_version"] == "0.2.7"
    assert row["min_support"] == "0.02"
    assert row["min_support_entities"] == 20
    assert row["max_support_entities"] == 59
    assert row["redundancy_threshold"] == "0.9"


def test_old_findings_without_redundancy_fields_index_as_nulls():
    record = {k: v for k, v in RECORD.items() if not k.startswith("redundancy_")}
    (row,) = finding_rows(RUN, [record])

    assert row["redundancy_group"] is None
    assert row["redundancy_group_size"] is None


def test_a_run_row_carries_a_fingerprint_of_the_table_shape():
    row = run_row(RUN, STATUS)
    assert row["table_fingerprint"] == table_fingerprint(
        ["NumberofProtons", "SpecificHeat", "Density"], 118
    )


def test_a_run_without_public_evidence_indexes_as_private_not_null():
    row = run_row(PRIVATE_RUN, {**STATUS, "source": PRIVATE_TABLE})

    assert row["public"] is False


def test_a_run_with_public_status_is_indexed_public_without_allowlist_membership():
    row = run_row(PRIVATE_RUN, {**STATUS, "source": PRIVATE_TABLE, "public": True})

    assert row["public"] is True


def test_a_run_with_private_status_is_private_even_if_the_source_is_allowlisted():
    row = run_row(RUN, {**STATUS, "public": False})

    assert row["public"] is False


def test_a_public_allowlisted_source_is_indexed_public():
    row = run_row(RUN, STATUS)

    assert row["public"] is True


def test_a_run_that_failed_still_gets_a_row():
    """What has been mined is a different question from what was found."""
    row, findings = rows_for(
        RUN, {"outcome": "failed", "error": "spec does not fit the table", "source": TABLE}, []
    )
    assert row["run"] == RUN
    assert row["outcome"] == "failed"
    assert row["error"] == "spec does not fit the table"
    assert findings == []


def test_a_run_with_no_status_takes_its_table_from_the_findings():
    """The bucket holds runs older than some of the fields in the record."""
    row, findings = rows_for(RUN, {}, [RECORD])
    assert row["source"] == TABLE
    assert row["findings"] == 1
    assert findings[0]["source"] == TABLE


def test_the_indexed_columns_are_a_fixed_reviewed_list():
    """The index is the reports layer: findings and statistics, never a row of
    the customer's table (#24). Adding a column here is the moment that could
    stop being true, so the list is asserted rather than described."""
    assert row_names(FINDINGS_SCHEMA) == {
        "finding_id", "claim_id", "run", "source", "rank", "jaccard", "support",
        "redundancy_group", "redundancy_group_size",
        "left_only", "right_only", "both", "neither",
        "left_sql", "right_sql", "left_columns", "right_columns", "attribute_disjoint",
    }  # fmt: skip
    assert row_names(RUNS_SCHEMA) == {
        "run", "source", "rows", "table_fingerprint", "key", "outcome", "error",
        "public", "findings", "written",
        "indexed_at", "elapsed_seconds", "left_columns", "right_columns", "unassigned_columns",
        "engine", "pans_version", "min_support", "min_support_entities",
        "min_uncovered", "redundancy_threshold", "max_support_entities", "resolved_parameters",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("value", "expected"),
    [("20", 20), (20, 20), (20.7, 20), (None, None), ("", None), ("nope", None)],
)
def test_a_parameter_recorded_as_a_string_still_lands_in_an_integer_column(value, expected):
    row = run_row(RUN, {"resolved_parameters": {"min_support_entities": value}})
    assert row["min_support_entities"] == expected


def test_list_runs_omits_private_runs_entirely():
    client = _QueryClient(
        [
            _indexed_run("public", "spile-372020.uploads.sub_public", True),
            _indexed_run(PRIVATE_RUN, PRIVATE_TABLE, False),
        ],
        [],
    )

    assert [row["run"] for row in list_runs(client=client)] == ["public"]


def test_get_run_returns_none_for_a_private_run():
    client = _QueryClient([_indexed_run(PRIVATE_RUN, PRIVATE_TABLE, False)], [])

    assert get_run(PRIVATE_RUN, client=client) is None


def test_search_omits_private_findings_even_when_the_query_matches_a_column():
    client = _QueryClient(
        [_indexed_run(PRIVATE_RUN, PRIVATE_TABLE, False)],
        [_indexed_finding(PRIVATE_RUN, PRIVATE_TABLE)],
    )

    assert search(query="patient_id", client=client) == []


def test_get_finding_returns_nothing_for_a_finding_only_in_a_private_run():
    client = _QueryClient(
        [_indexed_run(PRIVATE_RUN, PRIVATE_TABLE, False)],
        [_indexed_finding(PRIVATE_RUN, PRIVATE_TABLE, "known-private-finding")],
    )

    assert get_finding("known-private-finding", client=client) == []


def test_public_status_serves_a_source_that_is_not_in_the_allowlist():
    client = _QueryClient(
        [_indexed_run("future-public", "spile-372020.uploads.sub_future", True)],
        [_indexed_finding("future-public", "spile-372020.uploads.sub_future", "future-finding")],
    )

    assert get_run("future-public", client=client)["run"] == "future-public"
    assert search(query="patient_id", client=client)[0]["finding_id"] == "future-finding"
