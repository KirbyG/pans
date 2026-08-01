import asyncio
import json

import pytest

from pans import index, server
from pans.server import CAVEAT, TOOL_LIMIT, build, qualify

# One row as `index.search` returns it: a finding joined to its run. The values
# are the demo run's top finding, which #33 establishes is a coincidence.
ROW = {
    "finding_id": "006399b3b3d21550",
    "claim_id": "cbeb2e5e5ce8016b",
    "run": "492c1d00-bee3-4690-9573-8c13316dd3db",
    "source": "spile-372020.uploads.sub_492c1d00bee3469095738c13316dd3db",
    "rank": 1,
    "jaccard": 1.0,
    "support": 42,
    "redundancy_group": "006399b3b3d21550",
    "redundancy_group_size": 2,
    "left_only": 0,
    "right_only": 0,
    "both": 42,
    "neither": 76,
    "left_sql": "`NumberofProtons` <= 42.0",
    "right_sql": "`SpecificHeat` >= 0.248",
    "left_columns": ["NumberofProtons"],
    "right_columns": ["SpecificHeat"],
    "attribute_disjoint": True,
    "key": "",
    "source_rows": 118,
    "engine": "pans.search.GreedyMiner",
    "pans_version": "0.2.7",
    "min_support": "0.02",
    "min_support_entities": 20,
    "min_uncovered": "0.5",
    "redundancy_threshold": "0.9",
    "resolved_parameters": {"coarse_cuts": "48"},
    "also_found_in": [
        {
            "run": "492c1d00-bee3-4690-9573-8c13316dd3db",
            "source": "spile-372020.uploads.sub_492c1d00bee3469095738c13316dd3db",
            "jaccard": 1.0,
            "support": 42,
        },
        {
            "run": "84d4a491-3d6e-4ee4-99bb-0f64e5794358",
            "source": "spile-372020.uploads.sub_84d4a4913d6e4ee499bb0f64e5794358",
            "jaccard": 1.0,
            "support": 42,
        },
    ],
}


def tools():
    return {tool.name: tool for tool in asyncio.run(build().list_tools())}


def invoke(name, arguments):
    """Call a tool and return what the client would parse out of it."""
    result = asyncio.run(build().call_tool(name, arguments))
    assert not result.is_error, result.content
    return json.loads(result.content[0].text)


# The three properties #28 calls the interesting part rather than the plumbing.


def test_the_tools_are_exactly_the_read_only_four():
    """There is no `submit`. Mining is a twenty-minute job, and the failure mode
    of an agent with a submit tool and a budget is a bill."""
    assert set(tools()) == {"search_findings", "get_finding", "list_runs", "get_run"}


def test_the_server_reports_its_package_version():
    assert build().version


def test_every_tool_is_annotated_read_only():
    for name, tool in tools().items():
        assert tool.annotations is not None, name
        assert tool.annotations.read_only_hint is True, name
        assert tool.annotations.destructive_hint is False, name


def test_no_tool_takes_a_table_and_returns_rows_from_it():
    """The raw layer is not reachable through this (#24). `source` narrows a
    search to findings already mined from a table; nothing accepts a table to
    read, a query to run, or a row count to fetch."""
    forbidden = {
        "all_runs",
        "include_private",
        "private",
        "public",
        "read_private",
        "sql",
        "table",
        "select",
        "where",
        "columns",
    }
    for name, tool in tools().items():
        arguments = set(tool.input_schema.get("properties", {}))
        assert not arguments & forbidden, name
    assert not hasattr(server, "read_columns")
    assert not hasattr(server, "read_membership")


def test_every_finding_carries_the_provenance_that_qualifies_it():
    """A tool result is what the model knows, so #30 lists what must be in it."""
    finding = qualify(ROW)
    assert finding["finding_id"] == ROW["finding_id"]
    assert finding["claim_id"] == ROW["claim_id"]
    assert finding["also_found_in"] == {
        "runs": 1,
        "run_ids": ["84d4a491-3d6e-4ee4-99bb-0f64e5794358"],
    }
    assert finding["statistics"]["jaccard"] == 1.0
    assert finding["statistics"]["support"] == 42
    assert finding["statistics"]["redundancy"] == {
        "group": "006399b3b3d21550",
        "size": 2,
    }
    assert finding["statistics"]["contingency"] == {
        "left_only": 0,
        "right_only": 0,
        "both": 42,
        "neither": 76,
    }
    assert finding["statistics"]["attribute_disjoint"] is True
    assert finding["mined_from"]["source"].endswith("sub_492c1d00bee3469095738c13316dd3db")
    assert finding["mined_from"]["rows"] == 118
    assert finding["mined_from"]["run"] == ROW["run"]
    assert finding["parameters"]["min_support"] == "0.02"
    assert finding["parameters"]["min_uncovered"] == "0.5"
    assert finding["parameters"]["redundancy_threshold"] == "0.9"
    assert finding["parameters"]["pans_version"] == "0.2.7"


def test_the_caveat_is_on_the_finding_rather_than_on_the_session():
    """A session-level note is one a model drops when it quotes one result."""
    assert qualify(ROW)["caveat"] == CAVEAT
    assert "no p-value" in CAVEAT.lower()
    assert "coincidence" in CAVEAT.lower()


def test_the_absent_p_value_is_a_stated_absence_not_a_missing_field():
    """#10 has not been built, so there is no significance to threshold on. The
    tool says so rather than leaving it to be inferred."""
    assert qualify(ROW)["statistics"]["p_value"] is None
    assert "significance" in CAVEAT.lower()


def test_the_chance_baseline_is_the_readme_arithmetic():
    """Expected Jaccard for independent sets of size m from n rows is about
    m / (2n - m). 42 of 118 gives 0.2165, so a perfect score is 4.6x chance --
    informative, and still a coincidence (#33)."""
    assert qualify(ROW)["statistics"]["expected_jaccard_if_independent"] == 0.2165


def test_a_finding_arrives_as_a_statement_that_can_be_run():
    finding = qualify(ROW)
    assert finding["left"]["statement"] == (
        "SELECT * FROM `spile-372020.uploads.sub_492c1d00bee3469095738c13316dd3db` "
        "WHERE `NumberofProtons` <= 42.0;"
    )


def test_a_run_that_named_a_key_column_selects_it_rather_than_a_star():
    finding = qualify({**ROW, "key": "entity_id"})
    assert finding["right"]["statement"].startswith("SELECT entity_id FROM ")


# What the boundary fixes rather than explains.


@pytest.fixture
def captured(monkeypatch):
    """Capture what the tool asks the index for, without a warehouse."""
    seen = {}

    def fake_search(**kwargs):
        seen.update(kwargs)
        return [ROW]

    monkeypatch.setattr(index, "search", fake_search)
    return seen


def test_the_boundary_fixes_disjointness_and_the_run_floor_on(captured):
    """`docs/architecture.md` puts anything mechanically enforceable below the
    interpretive layer, where it cannot be reasoned away."""
    invoke("search_findings", {"query": "density"})
    assert captured["attribute_disjoint_only"] is True
    assert captured["respect_run_floor"] is True


def test_neither_filter_is_reachable_as_a_tool_argument():
    arguments = set(tools()["search_findings"].input_schema.get("properties", {}))
    assert not arguments & {"attribute_disjoint_only", "respect_run_floor", "redundancy"}


def test_search_does_not_filter_findings_that_share_a_redundancy_group(monkeypatch):
    first = {**ROW, "finding_id": "first", "redundancy_group": "first"}
    second = {**ROW, "finding_id": "second", "redundancy_group": "first"}
    monkeypatch.setattr(index, "search", lambda **kwargs: [first, second])

    result = invoke("search_findings", {})

    assert result["returned"] == 2
    assert [finding["finding_id"] for finding in result["findings"]] == ["first", "second"]
    assert [finding["statistics"]["redundancy"]["group"] for finding in result["findings"]] == [
        "first",
        "first",
    ]


@pytest.mark.parametrize(
    ("asked", "used"), [(1000, TOOL_LIMIT), (0, 1), (-5, 1), (10, 10), (TOOL_LIMIT, TOOL_LIMIT)]
)
def test_the_limit_is_capped_whatever_is_asked_for(captured, asked, used):
    """A model that can pull the whole index into its context will."""
    invoke("search_findings", {"limit": asked})
    assert captured["limit"] == used


def test_a_missing_finding_says_so_rather_than_returning_an_empty_finding(monkeypatch):
    monkeypatch.setattr(index, "get_finding", lambda finding_id: [])
    result = invoke("get_finding", {"finding_id": "0000000000000000"})
    assert result["found_by"] == []
    assert "no finding" in result["error"]


def test_a_private_run_reports_exactly_like_an_unknown_run(monkeypatch):
    monkeypatch.setattr(index, "get_run", lambda run: None)

    private = invoke("get_run", {"run": "private-run"})
    unknown = invoke("get_run", {"run": "unknown-run"})

    assert private == {"run": "private-run", "error": "no run with that id"}
    assert unknown == {"run": "unknown-run", "error": "no run with that id"}


def test_get_finding_returns_one_entry_per_run_that_found_it(monkeypatch):
    """The point of a stable id is that two runs can agree they found the same
    thing (#32)."""
    monkeypatch.setattr(
        index, "get_finding", lambda finding_id: [ROW, {**ROW, "run": "other", "rank": 3}]
    )
    result = invoke("get_finding", {"finding_id": ROW["finding_id"]})
    assert result["runs"] == 2
    assert [entry["mined_from"]["run"] for entry in result["found_by"]] == [ROW["run"], "other"]
    assert all(entry["caveat"] == CAVEAT for entry in result["found_by"])


def test_a_run_record_carries_the_view_assignment_and_resolved_parameters(monkeypatch):
    monkeypatch.setattr(
        index,
        "get_run",
        lambda run: {
            "run": run,
            "source": "p.d.t",
            "rows": 118,
            "outcome": "succeeded",
            "indexed_at": "2026-07-31T12:34:56+00:00",
            "left_columns": ["a"],
            "right_columns": ["b"],
            "unassigned_columns": ["c"],
            "resolved_parameters": {"min_support": "0.02"},
        },
    )
    result = invoke("get_run", {"run": "492c1d00"})
    assert result["views"]["unassigned_columns"] == ["c"]
    assert result["indexed_at"] == "2026-07-31T12:34:56+00:00"
    assert result["resolved_parameters"]["min_support"] == "0.02"


def test_a_run_that_produced_nothing_is_still_a_run(monkeypatch):
    monkeypatch.setattr(
        index,
        "list_runs",
        lambda limit: [{"run": "0c635938", "outcome": "failed", "error": "no numeric column"}],
    )
    result = invoke("list_runs", {})
    assert result["runs"][0]["outcome"] == "failed"
    assert result["runs"][0]["error"] == "no numeric column"
