from pans.profile import (
    MIN_NON_NULL,
    ColumnProfile,
    profile_from_row,
    profile_query,
    suggested_sample,
)


def column(**overrides) -> ColumnProfile:
    fields = {
        "name": "census_income",
        "rows": 2215,
        "nulls": 0,
        "distinct": 1987,
        "decimals": 0,
        "divisible_by_5": 0.2,
        "divisible_by_10": 0.1,
        "low": 8000.0,
        "high": 210000.0,
        "integral": True,
        "exact_bounds": True,
    }
    return ColumnProfile(**{**fields, **overrides})


def aggregate_row(count=2215, **overrides) -> dict:
    row = {
        "row_count": count,
        "n_0": 0,
        "d_0": 1987,
        "p_0": 0,
        "f_0": 400,
        "t_0": 200,
        "i_0": count,
        "lo_0": 8000.0,
        "hi_0": 210000.0,
        "q5_0": 12000.0,
        "q95_0": 180000.0,
    }
    return {**row, **overrides}


def test_the_query_asks_for_every_aggregate_once_per_column():
    sql = profile_query("p.d.t", ["a", "b"])

    assert sql.count("COUNT(DISTINCT") == 2
    assert sql.count("APPROX_QUANTILES") == 4, "p5 and p95 per column"
    assert sql.startswith("SELECT COUNT(*) AS row_count")
    assert "FROM `p.d.t`" in sql


def test_decimal_places_are_read_from_the_formatted_value():
    sql = profile_query("p.d.t", ["a"])

    # Reading the float's binary expansion would report 17 places for a value
    # someone typed as 0.1; formatting then trimming reads what was recorded.
    assert "RTRIM(FORMAT(" in sql
    assert "STRPOS(" in sql


def test_sampling_is_requested_only_when_asked_for():
    assert "TABLESAMPLE" not in profile_query("p.d.t", ["a"])
    assert "TABLESAMPLE SYSTEM (5.0 PERCENT)" in profile_query("p.d.t", ["a"], 5.0)


def test_a_large_table_reports_true_extrema():
    profile = profile_from_row("p.d.t", ["census_income"], aggregate_row())

    assert profile.columns[0].exact_bounds
    assert (profile.columns[0].low, profile.columns[0].high) == (8000.0, 210000.0)


def test_a_small_table_reports_quantiles_because_extrema_are_records():
    profile = profile_from_row("p.d.t", ["census_income"], aggregate_row(count=217))
    only = profile.columns[0]

    assert not only.exact_bounds
    assert (only.low, only.high) == (12000.0, 180000.0), "p5 and p95, not min and max"
    assert "(p5-p95)" in only.render()


def test_a_column_with_too_few_values_is_suppressed_entirely():
    scarce = column(rows=1000, nulls=1000 - (MIN_NON_NULL - 1))

    assert scarce.suppressed
    assert "suppressed" in scarce.render()
    assert "8,000" not in scarce.render(), "no range for a handful of individuals"


def test_a_column_whose_values_are_all_distinct_and_whole_reads_as_a_key():
    assert column(distinct=2215, integral=True).identifier_like
    assert not column(distinct=1987, integral=True).identifier_like


def test_an_all_distinct_measurement_with_decimals_is_not_a_key():
    # Every one of worldbank's 52 float columns is all-distinct across 217
    # countries, and none of them is a key.
    measure = column(rows=217, distinct=217, integral=False, decimals=6)

    assert not measure.identifier_like


def test_round_number_pileup_marks_a_reported_figure():
    assert column(divisible_by_10=0.68).reported_not_measured
    assert not column(divisible_by_10=0.09).reported_not_measured


def test_a_small_integral_code_column_is_not_read_as_reported():
    # treatment_arm in {0,1,2}: every value divides by 10 or not by accident,
    # and roundness carries no information about who recorded it.
    code = column(distinct=3, integral=True, divisible_by_10=1.0, low=0.0, high=2.0)

    assert code.integral_small_range
    assert not code.reported_not_measured


def test_the_format_spec_carries_precision_and_grouping():
    assert column(decimals=0, high=210000.0).format_spec().endswith(",.0f}")
    assert column(decimals=3, high=1.0).format_spec().endswith(".3f}")
    assert "," not in column(decimals=3, high=1.0).format_spec(), "no grouping under 10,000"


def test_the_rendered_line_carries_what_the_proposer_reads():
    line = column(decimals=0).render()

    assert "census_income" in line
    assert "distinct 1,987" in line
    assert "null 0.0%" in line


def test_a_sampled_profile_says_so_because_cardinality_degrades():
    profile = profile_from_row("p.d.t", ["census_income"], aggregate_row(), sampled=True)

    assert "aggregates from a sample" in profile.render()


def test_a_null_heavy_column_reports_its_null_rate():
    profile = profile_from_row("p.d.t", ["census_income"], aggregate_row(n_0=443))

    assert "null 20.0%" in profile.columns[0].render()


def test_sampling_is_skipped_for_tables_that_fit():
    assert suggested_sample(2215) == 0.0
    assert suggested_sample(1_000_000) > 0
    assert suggested_sample(1_000_000) < 100


def test_profiling_needs_at_least_one_column():
    import pytest

    with pytest.raises(ValueError, match="no columns"):
        profile_query("p.d.t", [])
