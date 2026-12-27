import re
from datetime import date, timedelta

import duckdb
import pytest

from cdp.database import open_database
from cdp.pipeline import AnswerChanged, check_same_patients, run_pipeline
from cdp.privacy import BadKey, made_up_id, read_key, shift_days
from cdp.question import Question, matching_patients
from tests.find_real_details import find_real_details
from tests.make_data import condition, drug, lab, patient, write_folder

KEY = b"test-key-only-for-made-up-data-0123456789"
QUESTION = Question(diagnosis="44054006", drug="metformin", lab="4548-4", above=5.7, lab_timing="after", min_age=18)
IDS = [f"{number:04}" for number in range(1, 13)]


@pytest.fixture
def folder(tmp_path):
    return write_folder(tmp_path / "data", patients=[patient(i) for i in IDS], conditions=[condition(i) for i in IDS],
                        medications=[drug(i, stop="2012-03-01T08:00:00Z") for i in IDS],
                        observations=[lab(i) for i in IDS] + [lab("9999")])


def test_no_identifying_detail_in_any_output_file(folder, tmp_path):
    run_pipeline(folder, tmp_path / "out", QUESTION, KEY)
    with open_database(tmp_path / "out") as con:
        tables = [row[0] for row in con.execute(
            "select table_name from duckdb_tables() where database_name = 'private'").fetchall()]
        text = " ".join(str(con.execute(f"select * from private.{table}").fetchall()) for table in tables)
    files = [path for path in (tmp_path / "out").iterdir()]
    text += " ".join(path.read_bytes().decode("latin-1") for path in files)
    assert {path.name for path in files} == {"private.duckdb", "rejected_rows.csv", "rule_report.csv"}
    for secret in ["Testfirst", "Testlast", "999-00", "Test Street", "Boston", "02101", "visit-", "payer", "9999"]:
        assert secret not in text
    for i in IDS:
        assert not re.search(rf"\b[SX]?{i}\b", text.replace(f"P{i}", ""))


def test_made_up_ids_are_stable_and_depend_on_the_key():
    assert made_up_id(KEY, "0001") == made_up_id(KEY, "0001")
    assert made_up_id(KEY, "0001") != made_up_id(KEY, "0002")
    assert made_up_id(KEY, "0001") != made_up_id(b"another key", "0001")


def test_shift_is_one_to_365_days_and_differs_between_patients():
    shifts = [shift_days(KEY, str(number)) for number in range(5000)]
    assert (min(shifts), max(shifts)) == (1, 365)


def test_every_date_of_a_patient_moves_by_the_same_days(tmp_path):
    real_dates = {
        ("patients", "birth_date"): "1960-05-01", ("patients", "death_date"): "2020-02-29",
        ("diagnoses", "start_date"): "2010-01-01", ("diagnoses", "stop_date"): "2011-06-30",
        ("drugs", "start_date"): "2012-01-01", ("drugs", "stop_date"): "2012-03-01", ("labs", "date"): "2015-03-01",
    }
    folder = write_folder(tmp_path / "data", patients=[patient(i, death="2020-02-29") for i in IDS],
                          conditions=[condition(i, stop="2011-06-30") for i in IDS],
                          medications=[drug(i, stop="2012-03-01T08:00:00Z") for i in IDS], observations=[lab(i) for i in IDS])
    run_pipeline(folder, tmp_path / "out", QUESTION, KEY)
    with open_database(tmp_path / "out") as con:
        date_columns = con.execute("""select table_name, column_name from duckdb_columns()
                                      where database_name = 'private' and data_type = 'DATE'""").fetchall()
        assert set(date_columns) == set(real_dates)  # a new date column must be added here too
        for (table, column), real_date in real_dates.items():
            moved = dict(con.execute(f"select patient_id, ?::date - {column} from private.{table}", [real_date]).fetchall())
            assert moved == {made_up_id(KEY, i): shift_days(KEY, i) for i in IDS}


def test_ages_90_and_over_are_grouped(tmp_path):
    today = date.today()
    people = {  # ID: birth date, death date, whether the birth date must be hidden
        "alive-92": (f"{today.year - 93}-01-01", "", True),
        "alive-85": (f"{today.year - 85}-01-01", "", False),
        "died-on-90th-birthday": ("1920-05-01", "2010-05-01", True),
        "died-at-89": ("1920-05-01", "2010-04-20", False),
        "died-long-ago": ("1910-05-01", "1980-05-01", False),
    }
    folder = write_folder(tmp_path / "data", patients=[patient(i, birth=b, death=d) for i, (b, d, _) in people.items()],
                          conditions=[condition("alive-92", start="1980-01-01"), condition("alive-92", start=str(today))],
                          medications=[drug("alive-92", start=f"{today}T00:00:00Z")])
    run_pipeline(folder, tmp_path / "out", QUESTION, KEY)
    with open_database(tmp_path / "out") as con:
        birth_dates = dict(con.execute("select patient_id, birth_date from private.patients").fetchall())
        ages = con.execute("select max(age_at_start) from private.diagnoses union all "
                           "select max(age_at_start) from private.drugs").fetchall()
        assert len(matching_patients(con, Question(drug="metformin", min_age=90), schema="private")) == 1
    assert {i: birth_dates[made_up_id(KEY, i)] is None for i in people} == {i: hide for i, (_, _, hide) in people.items()}
    assert ages == [(90,), (90,)]
    report = (tmp_path / "out" / "rule_report.csv").read_text()
    assert 'patients.csv,"birth date hidden, age 90 or over",changed,2' in report
    assert "conditions.csv,age 90 or over grouped as 90+,changed,1" in report
    assert "medications.csv,age 90 or over grouped as 90+,changed,1" in report


def test_birth_date_is_hidden_when_shifting_makes_a_patient_look_90(tmp_path):
    today = date.today()
    ids = [f"{number:04}" for number in range(50)]
    folder = write_folder(tmp_path / "data", patients=[patient(i, birth=str(date(today.year - 90, today.month, 1)
                                                                            + timedelta(days=60))) for i in ids])
    run_pipeline(folder, tmp_path / "out", QUESTION, KEY)
    with open_database(tmp_path / "out") as con:
        left = {row[0] for row in con.execute("select patient_id from private.patients where birth_date is not null").fetchall()}
    assert left and all(shift_days(KEY, i) < 62 for i in ids if made_up_id(KEY, i) in left)


@pytest.mark.parametrize("birth, counts", [("1992-03-01", True), ("1992-03-02", False)])
def test_18th_birthday_gives_the_same_answer_after_shifting(tmp_path, birth, counts):
    # Shifting this birth date can move it past 29 February 1992, which adds a day to the first 18 years.
    ids = [f"{number:04}" for number in range(200)]
    folder = write_folder(tmp_path / "data", patients=[patient(i, birth=birth) for i in ids],
                          conditions=[condition(i) for i in ids],
                          medications=[drug(i, start="2010-03-01T08:00:00Z") for i in ids],
                          observations=[lab(i) for i in ids])
    run_pipeline(folder, tmp_path / "out", QUESTION, KEY)
    with open_database(tmp_path / "out") as con:
        assert len(matching_patients(con, QUESTION, schema="private")) == (200 if counts else 0)


def test_run_stops_if_shifting_changes_the_answer():
    con = duckdb.connect()
    con.execute("create schema clean")
    con.execute("create schema private")
    con.execute("create table id_map as select 'a' as real_id, 'P1' as fake_id")
    for schema, start in [("clean", "2020-01-01"), ("private", "2022-01-01")]:
        name = "a" if schema == "clean" else "P1"
        con.execute(f"create table {schema}.patients as select '{name}' as patient_id")
        con.execute(f"create table {schema}.drugs as select '{name}' as patient_id, 'metformin' as drug, "
                    f"date '{start}' as start_date, 40 as age_at_start")
        con.execute(f"create table {schema}.labs as select '{name}' as patient_id, 'x' as code, date '2021-01-01' as date")
    with pytest.raises(AnswerChanged):
        check_same_patients(con, Question(drug="metformin", lab="x", lab_timing="after"))


def test_description_that_names_the_patient_is_removed(tmp_path):
    row = condition("0001").replace("Test condition", "Seen Testfirst0001 Testlast0001 today")
    folder = write_folder(tmp_path / "data", patients=[patient("0001")], conditions=[row, condition("0001")])
    run_pipeline(folder, tmp_path / "out", QUESTION, KEY)
    log = (tmp_path / "out" / "rejected_rows.csv").read_text()
    assert "conditions.csv,2,identifying text" in log and "Testlast" not in log


@pytest.mark.parametrize("file, row", [
    ("conditions", condition("0001", code="999-00-0001")),
    ("medications", drug("0001").replace("860975", "999-00-0001")),
    ("observations", lab("0001", code="999-00-0001")),
    ("observations", lab("0001", code="new-lab", unit="999-00-0001")),
    ("conditions", condition("0001", code="Testfirst0001 Testmaiden")),
])
def test_identifying_text_in_any_copied_column_is_removed(tmp_path, file, row):
    person = patient("0001").replace("Testlast0001,,,", "Testlast0001,,Testmaiden,")
    folder = write_folder(tmp_path / "data", patients=[person], **{file: [row]})
    run_pipeline(folder, tmp_path / "out", QUESTION, KEY)
    assert (tmp_path / "out" / "rejected_rows.csv").read_text().count(f"{file}.csv,2,identifying text") == 1
    assert not find_real_details(folder, tmp_path / "out")


@pytest.mark.parametrize("key", [None, "", "short"])
def test_missing_or_short_key_stops_the_run(monkeypatch, key):
    monkeypatch.delenv("CDP_SECRET_KEY", raising=False)
    if key is not None:
        monkeypatch.setenv("CDP_SECRET_KEY", key)
    with pytest.raises(BadKey):
        read_key()
