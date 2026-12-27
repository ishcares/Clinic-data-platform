import csv
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cdp.api import create_app
from cdp.question import DEFAULT_QUESTION, Question, load_question

LAB_UNITS = Path(__file__).parent.parent / "cdp" / "reference" / "lab_units.csv"


@pytest.fixture
def web(out):
    return TestClient(create_app(out))


def test_answer_is_only_a_count(web):
    response = web.get("/count", params={"drug": "metformin"})
    assert (response.status_code, response.json()) == (200, {"patients": 10})


def test_small_count_is_refused_without_the_number(web):
    response = web.get("/count", params={"diagnosis": "44054006"})
    assert (response.status_code, response.json()) == (403, {"detail": "Refused"})


@pytest.mark.parametrize("params", [{}, {"drug": "metformin", "abov": "5.7"}, {"drug": "metformin", "min_age": "x"},
                                    {"drug": "metformin", "above": "5.7"}])
def test_unclear_questions_are_refused(web, params):
    assert web.get("/count", params=params).status_code == 422


@pytest.mark.parametrize("path", ["/patients", "/labs", "/audit-log", "/audit-reset", "/private.duckdb"])
def test_there_is_no_page_that_shows_records(web, path):
    assert web.get(path).status_code == 404


def test_page_loads_and_shows_no_data_or_log(web):
    response = web.get("/")
    assert response.status_code == 200 and "<form>" in response.text
    assert "audit" not in response.text.lower() and "http" not in response.text  # nothing is loaded from elsewhere


def test_load_example_gives_the_settings_from_the_question_file_and_no_answer(web):
    example = web.get("/example").json()
    assert Question(**example) == load_question(DEFAULT_QUESTION) and "patients" not in example
    assert example["text"]  # the page shows this, so a click always changes something


def test_lab_names_on_the_page_show_the_unit_the_data_is_cleaned_to(web):
    units = {row["code"]: row["unit"] for row in csv.DictReader(LAB_UNITS.open(encoding="utf-8"))}
    labs = web.get("/names").json()["lab"]
    assert len(labs) == 8 and all(name.endswith(f" {units[code]}") for code, name in labs.items())


@pytest.mark.parametrize("params, message", [
    ({}, "Fill in at least a diagnosis, a drug or a lab test"),
    ({"drug": "metformin", "above": 5.7}, "A lab value or a test day needs a lab test. Fill in the lab test too"),
    ({"lab": "4548-4", "above": 5.7, "below": 5.0}, "'Above' must be smaller than 'below'"),
    ({"lab": "4548-4", "above": 5.7, "below": 5.7}, "'Above' must be smaller than 'below'"),
    ({"drug": "metformin", "min_age": 91}, "Ages 90 and over are grouped to protect privacy, so ask for 90 or less"),
    ({"lab": "4548-4", "min_age": 18},
     "An age or a test day is measured from the start day. Fill in a drug or a diagnosis too")])
def test_messages_are_in_plain_english(web, params, message):
    assert web.get("/count", params=params).json()["detail"][0]["msg"] == f"Value error, {message}"


def test_server_does_not_start_without_a_database(tmp_path):
    with pytest.raises(FileNotFoundError):
        create_app(tmp_path)
