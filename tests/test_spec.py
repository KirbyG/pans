import pytest

from pans.spec import JobSpec, SpecError, ViewSpec, describe

MINEABLE = ["census_pop", "census_income", "census_age", "crime_murders", "crime_theft", "other"]

MINIMAL = """
source: proj.data.communities
destination: gs://bucket/out.jsonl
views:
  left:  {prefix: "census_"}
  right: {prefix: "crime_"}
"""


def test_minimal_spec_parses_and_resolves():
    spec = JobSpec.parse(MINIMAL)
    left, right = spec.resolve(MINEABLE)

    assert spec.source == "proj.data.communities"
    assert spec.destination == "gs://bucket/out.jsonl"
    assert left == ["census_pop", "census_income", "census_age"]
    assert right == ["crime_murders", "crime_theft"]


def test_unassigned_columns_are_reported_not_rejected():
    spec = JobSpec.parse(MINIMAL)
    assert spec.unassigned(MINEABLE) == ["other"]
    assert "1 unassigned" in describe(spec, *spec.resolve(MINEABLE), MINEABLE)


def test_rest_view_takes_what_the_other_leaves():
    spec = JobSpec.parse(MINIMAL.replace('right: {prefix: "crime_"}', "right: {rest: true}"))
    left, right = spec.resolve(MINEABLE)

    assert left == ["census_pop", "census_income", "census_age"]
    assert right == ["crime_murders", "crime_theft", "other"]
    assert spec.unassigned(MINEABLE) == []


def test_explicit_column_lists_work_in_either_form():
    listed = JobSpec.parse(
        MINIMAL.replace('left:  {prefix: "census_"}', "left: [census_pop, census_age]")
    )
    mapped = JobSpec.parse(
        MINIMAL.replace('left:  {prefix: "census_"}', "left: {columns: [census_pop, census_age]}")
    )
    assert (
        listed.resolve(MINEABLE)[0] == mapped.resolve(MINEABLE)[0] == ["census_pop", "census_age"]
    )


def test_pattern_selects_by_regex():
    spec = JobSpec.parse(
        MINIMAL.replace('left:  {prefix: "census_"}', 'left: {pattern: "pop|age"}')
    )
    assert spec.resolve(MINEABLE)[0] == ["census_pop", "census_age"]


def test_parameters_reach_the_miner():
    spec = JobSpec.parse(MINIMAL + "parameters:\n  min_support: 0.05\n  max_variables_left: 2\n")
    assert spec.parameters.min_support == 0.05
    assert spec.parameters.max_variables_left == 2
    assert spec.parameters.min_uncovered == 0.05, "unset parameters keep their default"


def test_read_as_carries_an_impersonation_target():
    spec = JobSpec.parse(MINIMAL + "read_as: reader@other-org.iam.gserviceaccount.com\n")
    assert spec.read_as.endswith(".iam.gserviceaccount.com")


def test_a_column_named_but_absent_is_rejected():
    spec = JobSpec.parse(MINIMAL.replace('left:  {prefix: "census_"}', "left: [census_pop, typo]"))
    with pytest.raises(SpecError, match="not in the table"):
        spec.resolve(MINEABLE)


def test_overlapping_views_are_rejected():
    spec = JobSpec.parse(MINIMAL.replace('right: {prefix: "crime_"}', 'right: {pattern: "pop"}'))
    with pytest.raises(SpecError, match="overlap"):
        spec.resolve(MINEABLE)


def test_a_view_matching_nothing_is_rejected():
    spec = JobSpec.parse(MINIMAL.replace('left:  {prefix: "census_"}', 'left: {prefix: "nope_"}'))
    with pytest.raises(SpecError, match="matches no mineable column"):
        spec.resolve(MINEABLE)


def test_both_views_rest_is_rejected():
    text = MINIMAL.replace('left:  {prefix: "census_"}', "left: {rest: true}").replace(
        'right: {prefix: "crime_"}', "right: {rest: true}"
    )
    with pytest.raises(SpecError, match="only one view may be rest"):
        JobSpec.parse(text)


def test_view_needs_exactly_one_selector():
    with pytest.raises(SpecError, match="exactly one"):
        ViewSpec.parse({"prefix": "a", "pattern": "b"}, "views.left")
    with pytest.raises(SpecError, match="exactly one"):
        ViewSpec.parse({}, "views.left")


@pytest.mark.parametrize(
    "text, message",
    [
        (
            "source: bad\ndestination: gs://b/o\nviews: {left: [a], right: [b]}",
            "project.dataset.table",
        ),
        ("destination: gs://b/o\nviews: {left: [a], right: [b]}", "missing required key: source"),
        ("source: p.d.t\nviews: {left: [a], right: [b]}", "missing required key: destination"),
        ("source: p.d.t\ndestination: gs://b/o", "missing required key: views"),
        ("source: p.d.t\ndestination: gs://b/o\nviews: {left: [a]}", "keys left and right"),
        ("[]", "must be a mapping"),
    ],
)
def test_malformed_specs_say_what_is_wrong(text, message):
    with pytest.raises(SpecError, match=message):
        JobSpec.parse(text)


def test_unknown_parameter_is_rejected_rather_than_ignored():
    with pytest.raises(SpecError, match="unknown parameters"):
        JobSpec.parse(MINIMAL + "parameters:\n  min_supprot: 0.05\n")


def test_views_all_draws_both_sides_from_every_mineable_column():
    spec = JobSpec.parse(
        MINIMAL.replace(
            'views:\n  left:  {prefix: "census_"}\n  right: {prefix: "crime_"}', "views: all"
        )
    )
    left, right = spec.resolve(MINEABLE)

    assert spec.shared
    assert left == right == MINEABLE, "one pool; the miner enforces disjointness per pair"
    assert spec.unassigned(MINEABLE) == []


def test_views_all_is_the_only_string_form_accepted():
    with pytest.raises(SpecError, match='views as a string must be "all"'):
        JobSpec.parse(
            MINIMAL.replace(
                'views:\n  left:  {prefix: "census_"}\n  right: {prefix: "crime_"}',
                "views: everything",
            )
        )


def test_views_all_still_needs_a_mineable_column():
    spec = JobSpec.parse(
        MINIMAL.replace(
            'views:\n  left:  {prefix: "census_"}\n  right: {prefix: "crime_"}', "views: all"
        )
    )
    with pytest.raises(SpecError, match="no mineable columns"):
        spec.resolve([])


def test_an_explicit_key_is_checked_against_the_table():
    spec = JobSpec.parse(MINIMAL + "key: entity_id\n")

    assert spec.resolve_key([], ["entity_id", *MINEABLE]) == "entity_id"
    with pytest.raises(SpecError, match="key column 'entity_id' is not in the table"):
        spec.resolve_key([], MINEABLE)


def test_a_key_is_guessed_only_when_one_column_looks_like_one():
    spec = JobSpec.parse(MINIMAL)

    assert spec.resolve_key(["entity_id"], ["entity_id", *MINEABLE]) == "entity_id"
    assert spec.resolve_key([], MINEABLE) == "", "no candidate means select everything"
    assert spec.resolve_key(["a_id", "b_id"], MINEABLE) == "", "ambiguous means select everything"
