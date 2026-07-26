import pytest

from pans.ingest import bigquery_schema, parse_view_header, safe_name


def write(tmp_path, name, *lines):
    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n")
    return path


def test_safe_name_replaces_disallowed_characters():
    assert safe_name("MEAN_HYP:1") == "MEAN_HYP_1"
    assert safe_name("bio10:TMeanWarmQuarter") == "bio10_TMeanWarmQuarter"
    assert safe_name(" spaced name ") == "spaced_name"


def test_safe_name_prefixes_leading_digit():
    assert safe_name("1st") == "_1st"


def test_safe_name_rejects_names_that_vanish():
    with pytest.raises(ValueError):
        safe_name("///")


def test_enabled_mask_is_read_and_offset_past_the_id_column(tmp_path):
    path = write(tmp_path, "v.csv", "ID,a,b,c", "enabled_col,T,T,F", "s1,1,2,3")
    schema = parse_view_header(path)

    assert schema.names == ["ID", "a", "b", "c"]
    assert schema.enabled == [True, True, True, False]
    assert schema.enabled_names() == ["ID", "a", "b"]
    assert schema.header_rows == 2


def test_missing_mask_enables_everything(tmp_path):
    path = write(tmp_path, "v.csv", "ID,a,b", "s1,1,2")
    schema = parse_view_header(path)

    assert schema.enabled == [True, True, True]
    assert schema.header_rows == 1


def test_trailing_type_annotation_is_stripped(tmp_path):
    path = write(tmp_path, "v.csv", "ID,a,b # type=N", "s1,1,2")
    assert parse_view_header(path).original == ["ID", "a", "b"]


def test_mask_of_wrong_width_is_rejected(tmp_path):
    path = write(tmp_path, "v.csv", "ID,a,b,c", "enabled_col,T,T", "s1,1,2,3")
    with pytest.raises(ValueError, match="mask has 2 flags"):
        parse_view_header(path)


def test_empty_file_is_rejected(tmp_path):
    path = tmp_path / "v.csv"
    path.write_text("")
    with pytest.raises(ValueError, match="empty"):
        parse_view_header(path)


def test_identifier_column_stays_string_and_the_rest_are_numeric(tmp_path):
    path = write(tmp_path, "v.csv", "ID,a,b", "s1,1,2")
    types = {f["name"]: f["type"] for f in bigquery_schema(parse_view_header(path))}

    assert types == {"ID": "STRING", "a": "FLOAT64", "b": "FLOAT64"}


def test_disabled_columns_stay_string_since_they_need_not_be_numeric(tmp_path):
    # The teeth dataset's disabled folds column holds labels like "F:EU".
    path = write(tmp_path, "v.csv", "ID,a,folds", "enabled_col,T,F", "s1,1,F:EU")
    types = {f["name"]: f["type"] for f in bigquery_schema(parse_view_header(path))}

    assert types == {"ID": "STRING", "a": "FLOAT64", "folds": "STRING"}
