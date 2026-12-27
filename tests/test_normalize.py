import duckdb
import pytest

from cdp.ingest import load_folder
from cdp.normalize import normalize
from tests.make_data import condition, drug, lab, patient, write_folder


@pytest.fixture
def clean(tmp_path):
    """Give it rows, get back a cleaned database. Patient 0001, born 1960-05-01, is always there."""
    def build(**rows):
        rows["patients"] = [patient("0001"), *rows.get("patients", [])]
        con = duckdb.connect()
        load_folder(con, write_folder(tmp_path, **rows))
        normalize(con)
        return con
    return build


def rejected(con):
    return con.execute("select file, line, rule from rejected_rows order by file, line").fetchall()


def test_same_day_retests_are_kept_but_exact_copies_are_removed(clean):
    morning, afternoon = lab("0001", date="2015-03-01T09:00:00Z"), lab("0001", date="2015-03-01T15:00:00Z")
    con = clean(observations=[morning, afternoon, morning])
    assert rejected(con) == [("observations.csv", 4, "repeated row")]
    assert con.execute("select count(*) from clean.labs").fetchone() == (2,)


def test_timestamp_keeps_the_calendar_day_as_written(clean):
    con = clean(observations=[lab("0001", date="2015-03-01T23:59:59Z")])
    assert con.execute("select date::text from clean.labs").fetchone() == ("2015-03-01",)


@pytest.mark.parametrize("date", ["2015-02-30", "2015-13-01", "01/03/2015", "2015-3-1", "2999-01-01", "0001-01-01", "soon"])
def test_impossible_dates_are_rejected(clean, date):
    con = clean(conditions=[condition("0001", start=date)])
    assert rejected(con) == [("conditions.csv", 2, "impossible date")]


def test_unknown_patient_blank_value_and_before_birth_are_rejected(clean):
    con = clean(conditions=[condition("9999"), condition("0001", code=""), condition("0001", start="1950-01-01")])
    assert rejected(con) == [("conditions.csv", 2, "unknown patient"), ("conditions.csv", 3, "blank required value"),
                             ("conditions.csv", 4, "before birth")]


def test_a_rejected_patient_takes_their_records_with_them(clean):
    con = clean(patients=[patient("0002", birth="1980-02-31")], conditions=[condition("0002")])
    assert rejected(con) == [("conditions.csv", 2, "unknown patient"), ("patients.csv", 3, "impossible date")]


def test_second_row_for_the_same_patient_is_rejected(clean):
    con = clean(patients=[patient("0001", birth="1999-01-01")])
    assert rejected(con) == [("patients.csv", 3, "repeated patient ID")]


def test_stop_status_says_only_what_is_known(clean):
    con = clean(medications=[drug("0001", stop="2012-06-01T08:00:00Z"), drug("0001", stop=""),
                             drug("0001", stop="2011-12-25T08:00:00Z"), drug("0001", stop="2012-02-31")])
    rows = con.execute("select stop_status, stop_date::text from clean.drugs order by 1, 2").fetchall()
    assert rows == [("bad stop date", None), ("bad stop date", None), ("no stop date", None), ("stopped", "2012-06-01")]


@pytest.mark.parametrize("birth, start, age", [
    ("1990-06-15", "2008-06-14", 17), ("1990-06-15", "2008-06-15", 18), ("2000-02-29", "2018-02-28", 17),
])
def test_age_counts_birthdays(clean, birth, start, age):
    con = clean(patients=[patient("0002", birth=birth)], medications=[drug("0002", start=start)])
    assert con.execute("select age_at_start from clean.drugs").fetchone() == (age,)


@pytest.mark.parametrize("code, value, unit, expected", [
    ("4548-4", "48", "mmol/mol", (6.5, "%")),
    ("4548-4", "39", "mmol/mol", (5.7, "%")),
    ("2885-2", "70", "g/dL", (7.0, "g/dL")),
    ("2885-2", "7", "g/dL", (7.0, "g/dL")),
    ("10834-0", "2.7", "g/L", (2.7, "g/dL")),
    ("10834-0", "27", "g/L", (2.7, "g/dL")),
])
def test_each_lab_gets_one_unit(clean, code, value, unit, expected):
    con = clean(observations=[lab("0001", code=code, value=value, unit=unit)])
    assert con.execute("select value, unit from clean.labs").fetchone() == expected


@pytest.mark.parametrize("value, unit, rule", [
    ("6.5", "kg", "wrong unit"), ("6.5", "", "wrong unit"), ("48", "%", "impossible lab value"),
    ("high", "%", "not a number"), ("nan", "%", "not a number"), ("inf", "%", "not a number"),
])
def test_bad_lab_values_are_rejected(clean, value, unit, rule):
    con = clean(observations=[lab("0001", value=value, unit=unit)])
    assert rejected(con) == [("observations.csv", 2, rule)]


def test_every_loaded_row_is_either_kept_or_logged(clean):
    con = clean(observations=[lab("0001"), lab("0001"), lab("9999"), lab("0001", value="x"), lab("0001", date="bad")])
    kept = con.execute("select count(*) from clean.labs").fetchone()[0]
    assert (kept, len(rejected(con))) == (1, 4)
