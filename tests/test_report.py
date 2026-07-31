import json

from pans.report import digest, script
from pans.warehouse import as_records, read_findings

RESOLVED = {"min_support_entities": "44", "engine": "pans.search.GreedyMiner"}


def finding(rank=1, jaccard=0.8123, shared=False, **overrides) -> dict:
    record = {
        "rank": rank,
        "jaccard": jaccard,
        "support": 412,
        "left_only": 47,
        "right_only": 48,
        "both": 412,
        "neither": 1708,
        "left_sql": "census_income >= 21000.0 AND census_rented <= 0.32",
        "right_sql": "crime_thefts >= 1200.0",
        "left_columns": ["census_income", "census_rented"],
        "right_columns": ["census_rented"] if shared else ["crime_thefts"],
        "attribute_disjoint": not shared,
        "source": "proj.data.communities",
        "key": "entity_id",
        "resolved_parameters": dict(RESOLVED),
    }
    return {**record, **overrides}


def test_the_digest_reports_the_statistics_that_qualify_a_finding():
    text = digest([finding()])

    assert "1 redescription from proj.data.communities" in text
    assert "Jaccard 0.8123" in text
    assert "support 412 of 2,215" in text, "the contingency table carries the table's height"
    assert "left only 47, right only 48" in text
    assert "engine pans.search.GreedyMiner" in text


def test_both_renderings_produce_sql_against_the_source_table():
    for text in (digest([finding()]), script([finding()])):
        assert (
            "SELECT entity_id FROM `proj.data.communities`"
            " WHERE census_income >= 21000.0 AND census_rented <= 0.32;" in text
        )
        assert "SELECT entity_id FROM `proj.data.communities` WHERE crime_thefts >= 1200.0;" in text


def test_the_key_column_is_nameable_because_not_every_table_calls_it_id():
    assert "SELECT tract_id FROM" in digest([finding()], key="tract_id")
    assert "SELECT tract_id FROM" in script([finding()], key="tract_id")


def test_no_statement_is_wrapped_however_long_it_gets():
    long_predicate = " AND ".join(f"census_col_{n} >= {n}.0" for n in range(30))
    text = script([finding(left_sql=long_predicate)])

    statements = [line for line in text.splitlines() if line.startswith("SELECT")]
    assert any(long_predicate in line for line in statements), "a wrapped query cannot be pasted"


def test_a_pair_sharing_columns_is_marked_in_both_renderings():
    assert "shares census_rented" in digest([finding(shared=True)])
    assert "SHARES COLUMNS" in script([finding(shared=True)])


def test_a_disjoint_pair_carries_no_such_mark():
    assert "shares" not in digest([finding()])
    assert "SHARES COLUMNS" not in script([finding()])


def test_findings_are_rendered_strongest_first():
    text = digest([finding(rank=1, jaccard=0.9), finding(rank=2, jaccard=0.5)])

    assert text.index("0.9000") < text.index("0.5000")


def test_an_empty_run_renders_rather_than_failing():
    assert digest([]) == "no redescriptions"
    assert script([]).startswith("-- no redescriptions")


def test_a_run_that_found_nothing_still_has_to_reach_the_reader(tmp_path):
    empty = tmp_path / "findings.jsonl"
    empty.write_text("")

    assert read_findings(str(empty)) == []


def test_records_round_trip_from_what_a_run_actually_writes(tmp_path):
    import numpy as np

    from pans.mining import Literal, Redescription

    left = np.array([True, True, False, False])
    right = np.array([True, False, False, False])
    found = [
        Redescription(
            left=Literal("census_income", lower=21000.0),
            right=Literal("crime_thefts", lower=1200.0),
            left_extent=left,
            right_extent=right,
        )
    ]
    records = as_records(found, "proj.data.communities", RESOLVED, "entity_id")
    written = tmp_path / "findings.jsonl"
    written.write_text("\n".join(json.dumps(r) for r in records))

    text = digest(read_findings(str(written)))
    assert records[0]["finding_id"]
    assert records[0]["claim_id"]
    assert "SELECT entity_id FROM `proj.data.communities` WHERE `census_income` >= 21000.0;" in text
    assert "support 1 of 4" in text


def test_records_group_findings_by_extent_overlap():
    import numpy as np

    from pans.mining import Literal, Redescription

    found = [
        Redescription(
            left=Literal("a", lower=2.0),
            right=Literal("b", lower=2.0),
            left_extent=np.array([1, 1, 0, 0], dtype=bool),
            right_extent=np.array([1, 1, 0, 0], dtype=bool),
        ),
        Redescription(
            left=Literal("c", lower=1.0),
            right=Literal("d", lower=1.0),
            left_extent=np.array([0, 0, 1, 1], dtype=bool),
            right_extent=np.array([0, 0, 1, 1], dtype=bool),
        ),
        Redescription(
            left=Literal("e", lower=0.5),
            right=Literal("f", lower=0.5),
            left_extent=np.array([1, 1, 0, 0], dtype=bool),
            right_extent=np.array([1, 1, 0, 0], dtype=bool),
        ),
    ]

    records = as_records(
        found, "proj.data.communities", {**RESOLVED, "redundancy_threshold": "0.9"}
    )

    assert records[0]["redundancy_group"] == records[0]["finding_id"]
    assert records[2]["redundancy_group"] == records[0]["finding_id"]
    assert records[0]["redundancy_group_size"] == 2
    assert records[2]["redundancy_group_size"] == 2
    assert records[1]["redundancy_group"] == records[1]["finding_id"]
    assert records[1]["redundancy_group_size"] == 1


def test_records_honour_the_redundancy_threshold():
    import numpy as np

    from pans.mining import Literal, Redescription

    found = [
        Redescription(Literal("a"), Literal("b"), np.array([1, 1]), np.array([1, 1])),
        Redescription(Literal("c"), Literal("d"), np.array([1, 1]), np.array([1, 1])),
        Redescription(Literal("e"), Literal("f"), np.array([0, 1]), np.array([0, 1])),
    ]

    records = as_records(
        found, "proj.data.communities", {**RESOLVED, "redundancy_threshold": "1.1"}
    )

    assert [record["redundancy_group"] for record in records] == [
        record["finding_id"] for record in records
    ]
    assert [record["redundancy_group_size"] for record in records] == [1, 1, 1]


def test_findings_are_ordered_by_rank_not_by_line_order(tmp_path):
    shuffled = tmp_path / "findings.jsonl"
    shuffled.write_text(
        "\n".join(json.dumps(finding(rank=r, jaccard=j)) for r, j in [(2, 0.5), (1, 0.9)])
    )

    assert [r["rank"] for r in read_findings(str(shuffled))] == [1, 2]


def test_the_statement_uses_the_key_the_run_resolved():
    assert "SELECT entity_id FROM" in digest([finding(key="entity_id")])
    assert "SELECT entity_id FROM" in script([finding(key="entity_id")])


def test_a_run_that_identified_no_key_selects_everything():
    text = digest([finding(key="")])

    assert "SELECT * FROM `proj.data.communities`" in text, "wider still runs; a guess does not"
