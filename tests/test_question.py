from pathlib import Path

import duckdb
import pytest
from pydantic import ValidationError

from cdp.ingest import load_folder
from cdp.normalize import normalize
from cdp.question import Question, load_question, matching_patients
from tests.make_data import condition, drug, lab, patient, write_folder

RESEARCH = load_question(Path(__file__).parent.parent / "questions" / "metformin_hba1c.toml")


@pytest.fixture
def matches(tmp_path):
    """Patient 0001 meets every condition unless a test replaces one of the files."""
    def ask(question=RESEARCH, **rows):
        folder = write_folder(tmp_path, **{"patients": [patient("0001")], "conditions": [condition("0001")],
                                           "medications": [drug("0001")], "observations": [lab("0001")], **rows})
        con = duckdb.connect()
        load_folder(con, folder)
        normalize(con)
        return matching_patients(con, question, schema="clean")
    return ask


def test_patient_who_meets_every_condition_counts(matches):
    assert matches() == {"0001"}


@pytest.mark.parametrize("value, counts", [("5.7", False), ("5.8", True)])
def test_hba1c_must_be_above_the_limit(matches, value, counts):
    assert bool(matches(observations=[lab("0001", value=value)])) is counts


@pytest.mark.parametrize("date, counts", [("2012-01-01T23:59:59Z", False), ("2012-01-02T00:00:00Z", True)])
def test_hba1c_must_be_on_a_later_day(matches, date, counts):
    assert bool(matches(observations=[lab("0001", date=date)])) is counts


@pytest.mark.parametrize("birth, counts", [("1994-01-01", True), ("1994-01-02", False)])
def test_patient_must_be_18_on_the_first_metformin_day(matches, birth, counts):
    assert bool(matches(patients=[patient("0001", birth=birth)])) is counts


def test_first_metformin_day_is_used_even_when_later_rows_come_first(matches):
    later, first = drug("0001", start="2016-01-01T08:00:00Z"), drug("0001", start="2012-01-01T08:00:00Z")
    assert matches(medications=[later, first]) == {"0001"}


def test_diagnosis_counts_from_any_date(matches):
    assert matches(conditions=[condition("0001", start="2020-01-01")]) == {"0001"}


def test_one_test_must_be_both_high_and_late(matches):
    high_but_early = lab("0001", value="9.0", date="2011-01-01T09:00:00Z")
    late_but_low = lab("0001", value="5.0", date="2013-01-01T09:00:00Z")
    assert matches(observations=[high_but_early, late_but_low]) == set()


def test_many_matching_rows_count_one_patient_once(matches):
    assert len(matches(observations=[lab("0001", value=v) for v in ("6.1", "6.2", "6.3")])) == 1


def test_a_new_question_needs_no_new_code(matches):
    question = Question(drug="Insulin", lab="2339-0", below=100, lab_timing="before")
    assert matches(question, medications=[drug("0001", name="Insulin Lispro 100 UNT/ML [Humalog]")],
                   observations=[lab("0001", code="2339-0", value="90", unit="mg/dL", date="2011-01-01")]) == {"0001"}


@pytest.mark.parametrize("settings", [{}, {"min_age": 18}, {"drug": "metformin", "above": 5.7},
                                      {"lab": "4548-4", "lab_timing": "after"}, {"drug": "metformin", "treshold": 5.7}])
def test_unclear_questions_are_refused(settings):
    with pytest.raises(ValidationError):
        Question(**settings)
