import pytest

from pans.check import examine
from pans.mining import MiningParameters
from pans.spec import JobSpec
from pans.warehouse import TableSchema, check_destination

MINIMAL = """
source: proj.data.communities
destination: gs://bucket/out.jsonl
views:
  left:  {prefix: "census_"}
  right: {prefix: "crime_"}
"""


def schema(rows=2575, **overrides) -> TableSchema:
    fields = {
        "source": "proj.data.communities",
        "rows": rows,
        "numeric": [
            "entity_id",
            "census_pop",
            "census_income",
            "crime_murders",
            "crime_theft",
            "other",
        ],
        "non_numeric": ["state_name"],
        "mineable": ["census_pop", "census_income", "crime_murders", "crime_theft", "other"],
    }
    return TableSchema(**{**fields, **overrides})


def test_a_good_spec_reports_the_resolution_it_would_run():
    report = examine(JobSpec.parse(MINIMAL), schema())

    assert report.ok
    text = str(report)
    assert "2,575 rows, 5 mineable of 7 columns" in text
    assert "census_pop, census_income" in text
    assert "crime_murders, crime_theft" in text
    assert "unassigned" in text and "other" in text
    assert "gs://bucket/out.jsonl (bucket object)" in text


def test_dropped_columns_are_reported_with_the_reason():
    text = str(examine(JobSpec.parse(MINIMAL), schema()))

    assert "not numeric" in text and "state_name" in text
    assert "identity or geography" in text and "id" in text


def test_support_parameters_are_resolved_into_rows():
    text = str(examine(JobSpec.parse(MINIMAL), schema()))

    # 1% of 2575 is 25, above the floor of 20; 5% uncovered leaves 2447 at most.
    assert "cover 25 to 2,447 of 2,575 rows" in text


def test_the_absolute_floor_is_what_binds_on_a_small_table():
    text = str(examine(JobSpec.parse(MINIMAL), schema(rows=800)))

    assert "cover 20 to 760 of 800 rows" in text, "1% of 800 is 8, so the floor of 20 binds"


def test_a_table_too_small_for_its_parameters_is_an_error():
    spec = JobSpec.parse(MINIMAL + "parameters:\n  min_support: 0.5\n  min_uncovered: 0.6\n")
    report = examine(spec, schema(rows=100))

    assert not report.ok
    assert "no support window" in str(report)


def test_an_empty_table_is_an_error():
    report = examine(JobSpec.parse(MINIMAL), schema(rows=0))

    assert not report.ok
    assert "has no rows" in str(report)


def test_a_view_naming_a_dropped_column_says_which_mistake_it_is():
    spec = JobSpec.parse(
        MINIMAL.replace('left:  {prefix: "census_"}', "left: [census_pop, state_name, typo]")
    )
    report = examine(spec, schema())

    assert not report.ok
    text = str(report)
    assert "state_name (not numeric)" in text
    assert "typo (not in the table)" in text


def test_a_bad_destination_is_caught_before_the_run_not_after_it():
    spec = JobSpec.parse(MINIMAL.replace("gs://bucket/out.jsonl", "my-bucket/out.jsonl"))
    report = examine(spec, schema())

    assert not report.ok
    assert "destination must be" in str(report)


def test_the_schema_is_still_reported_when_the_views_do_not_fit():
    spec = JobSpec.parse(MINIMAL.replace('left:  {prefix: "census_"}', 'left: {prefix: "nope_"}'))
    report = examine(spec, schema())

    assert not report.ok
    text = str(report)
    assert "matches no mineable column" in text
    assert "2,575 rows" in text, "the schema is the context the error is read against"


def test_impersonation_is_shown_because_it_decides_what_is_readable():
    spec = JobSpec.parse(MINIMAL + "read_as: reader@other-org.iam.gserviceaccount.com\n")

    assert "reader@other-org.iam.gserviceaccount.com" in str(examine(spec, schema()))


@pytest.mark.parametrize(
    "destination, kind",
    [("gs://bucket/out.jsonl", "bucket object"), ("proj.data.findings", "BigQuery table")],
)
def test_both_destination_forms_are_accepted(destination, kind):
    assert check_destination(destination) == kind


def test_support_bounds_read_values_at_or_above_one_as_counts():
    parameters = MiningParameters(min_support=200, min_uncovered=100)

    assert parameters.support_bounds(1000) == (200, 900)


def test_the_resolved_key_is_reported_before_the_run():
    assert "key       entity_id" in str(examine(JobSpec.parse(MINIMAL), schema()))


def test_a_key_naming_a_column_that_is_not_there_is_an_error():
    report = examine(JobSpec.parse(MINIMAL + "key: sample_id\n"), schema())

    assert not report.ok
    assert "key column 'sample_id' is not in the table" in str(report)
