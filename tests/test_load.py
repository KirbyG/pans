import pytest

from pans.load import LoadError, as_json_rows, plan, read_csv, table_name

CSV = """id,census_income,census_rented,state_name
1,21000,0.32,VT
2,34500,0.11,NH
3,18200,0.48,ME
"""


def planned(text):
    header, rows, synthesised = read_csv(text)
    return plan(rows, header, synthesised)


def test_a_plain_csv_types_its_columns_by_inspecting_values():
    p = planned(CSV)
    kinds = {c.name: c.kind for c in p.columns}

    assert kinds == {
        "id": "FLOAT64",
        "census_income": "FLOAT64",
        "census_rented": "FLOAT64",
        "state_name": "STRING",
    }
    assert p.rows == 3


def test_a_numeric_column_survives_a_few_missing_values():
    text = "a,b\n1,x\n2,N/A\n3,y\n4,\n5,z\n6,w\n7,q\n8,r\n9,s\n10,t\n"
    kinds = {c.name: c.kind for c in planned(text).columns}

    assert kinds["a"] == "FLOAT64"
    assert kinds["b"] == "STRING", "mostly text stays text"


def test_a_column_of_labels_does_not_become_numeric():
    text = "n,grade\n1,A\n2,B\n3,C\n4,A\n5,B\n6,C\n7,A\n8,B\n9,C\n10,A\n"
    kinds = {c.name: c.kind for c in planned(text).columns}

    assert kinds == {"n": "FLOAT64", "grade": "STRING"}


def test_blanks_do_not_count_against_a_numeric_column():
    text = "v,w\n1,\n2,N/A\n3,3\n4,4\n5,5\n6,6\n7,7\n8,8\n9,9\n10,10\n"
    column = {c.name: c for c in planned(text).columns}["w"]

    assert column.kind == "FLOAT64"
    assert column.blank == 2, "the empty cell and the N/A are absent, not text"
    assert column.rejected == 0


def test_spreadsheet_number_shapes_parse():
    text = 'money,share,flag,paren\n"1,234",45%,true,(7)\n"2,000",50%,false,(8)\n'
    rows = list(as_json_rows(planned(text), read_csv(text)[1]))

    assert rows[0] == {"money": 1234.0, "share": 45.0, "flag": 1.0, "paren": -7.0}
    assert rows[1]["flag"] == 0.0


def test_names_are_rewritten_for_bigquery_and_the_originals_kept():
    p = planned("MEAN_HYP:1,MEAN_HYP:2\n1,2\n3,4\n")

    assert p.names == ["MEAN_HYP_1", "MEAN_HYP_2"]
    assert p.renamed == {"MEAN_HYP_1": "MEAN_HYP:1", "MEAN_HYP_2": "MEAN_HYP:2"}


def test_two_originals_sanitizing_to_one_name_are_kept_apart():
    p = planned("a:b,a-b\n1,2\n3,4\n")

    assert p.names == ["a_b", "a_b_1"], "BigQuery would reject a duplicate, naming neither"
    assert len(set(p.names)) == 2


def test_a_tab_separated_file_is_read_without_being_told():
    header, rows, _ = read_csv("a\tb\n1\t2\n3\t4\n")

    assert header == ["a", "b"]
    assert rows == [["1", "2"], ["3", "4"]]


def test_values_are_typed_by_the_plan_not_by_the_row():
    p = planned(CSV)
    rows = list(as_json_rows(p, read_csv(CSV)[1]))

    assert rows[0] == {
        "id": 1.0,
        "census_income": 21000.0,
        "census_rented": 0.32,
        "state_name": "VT",
    }
    assert isinstance(rows[0]["census_income"], float)


def test_a_missing_trailing_cell_becomes_null_rather_than_shifting():
    p = planned("a,b,c\n1,2,3\n4,5\n")
    rows = list(as_json_rows(p, read_csv("a,b,c\n1,2,3\n4,5\n")[1]))

    assert rows[1] == {"a": 4.0, "b": 5.0, "c": None}


@pytest.mark.parametrize(
    "text, message",
    [
        ("", "empty"),
        ("a,b\n", "header and no rows"),
        ("name,label\nfoo,bar\nbaz,qux\n", "nothing to mine"),
    ],
)
def test_a_file_that_cannot_become_a_table_says_why(text, message):
    with pytest.raises(LoadError, match=message):
        header, rows, _ = read_csv(text)
        plan(rows, header)


def test_a_table_name_is_safe_to_interpolate():
    assert table_name("p", "d", "My File (1).csv") == "p.d.My_File_1_csv"
    assert table_name("p", "d", "../../etc") == "p.d.etc"


def test_a_headerless_numeric_file_keeps_its_first_row():
    # An instrument export: tab-separated, CRLF, no header. Taking the first
    # line as column names loses an observation and names the columns after it.
    text = "11.365\t-261.697\r\n11.375\t-262.466\r\n11.385\t-263.930\r\n"
    header, rows, _ = read_csv(text)

    assert header == ["column_1", "column_2"]
    assert len(rows) == 3, "no row was consumed as a header"
    assert rows[0] == ["11.365", "-261.697"]


def test_a_real_header_is_still_treated_as_one():
    header, rows, _ = read_csv("depth,temperature\n11.365,-261.697\n")

    assert header == ["depth", "temperature"]
    assert len(rows) == 1


def test_a_header_with_one_numeric_name_is_still_a_header():
    # Mixed cells mean somebody wrote these names; only an all-numeric row is data.
    header, _, synthesised = read_csv("site,2024\nA,5\nB,6\n")

    assert header == ["site", "2024"]
    assert synthesised is False, "these names were written, not invented"


def test_a_headerless_file_says_its_names_were_invented():
    """`column_2` reaches the customer inside runnable SQL.

    The statement is correct — the table really does have that column — and it
    still means nothing to the person who sent the file unless something says
    it is the second column, left to right. Recognising that from the shape of
    the name would also fire on a customer whose own header says `column_1`.
    """
    header, rows, synthesised = read_csv("11.365\t-261.697\n11.375\t-262.466\n")

    told = plan(rows, header, synthesised)
    assert told.names == ["column_1", "column_2"]
    assert told.synthesised is True
    assert told.renamed == {}, "nothing was renamed: there was no name to rename"

    not_told = plan(rows, header)
    assert not_told.synthesised is False, "a plan nobody told must not claim to know"


def test_a_file_with_a_header_did_not_have_its_names_invented():
    header, rows, synthesised = read_csv("depth,temperature\n11.365,-261.697\n")
    planned = plan(rows, header, synthesised)

    assert planned.synthesised is False
    assert planned.names == ["depth", "temperature"]


def test_a_rewritten_name_is_not_an_invented_one():
    """#6 and #17 are different states and must not be conflated.

    `MEAN_HYP:1` becoming `MEAN_HYP_1` is a name the customer wrote, rewritten.
    `column_2` is a name nobody wrote at all.
    """
    header, rows, synthesised = read_csv("MEAN_HYP:1,b\n1,2\n3,4\n")
    planned = plan(rows, header, synthesised)

    assert planned.synthesised is False
    assert planned.renamed == {"MEAN_HYP_1": "MEAN_HYP:1"}
