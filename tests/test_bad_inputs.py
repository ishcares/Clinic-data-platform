"""Attacks on the pipeline. In examples/bad_inputs, 12 patients truly match, and each bad row tries to add one more."""
import csv
from pathlib import Path

import pytest

from cdp.guard import ask
from cdp.database import open_database
from cdp.pipeline import run_pipeline
from cdp.question import Question, load_question

PROJECT = Path(__file__).parent.parent
RESEARCH = load_question(PROJECT / "questions" / "metformin_hba1c.toml")


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    folder = tmp_path_factory.mktemp("out")
    run_pipeline(PROJECT / "examples" / "bad_inputs", folder, RESEARCH, b"test-key-only-for-made-up-data-0123456789")
    return folder


@pytest.fixture(scope="module")
def rejected(out):
    with open(out / "rejected_rows.csv", newline="", encoding="utf-8") as file:
        return {(row["file"], row["rule"]) for row in csv.DictReader(file)}


def test_no_bad_row_changes_the_answer(out):
    assert ask(open_database(out), RESEARCH).count == 12


@pytest.mark.parametrize("file, rule", [
    ("observations.csv", "wrong unit"),            # HbA1c of 6.5 kg
    ("observations.csv", "impossible lab value"),  # 48 mmol/mol wrongly labelled as 48 %
    ("observations.csv", "impossible date"),       # 30 February
    ("observations.csv", "not a number"),          # "nan", which a database treats as higher than 5.7
    ("observations.csv", "repeated row"),
    ("observations.csv", "broken line"),
    ("conditions.csv", "unknown patient"),
    ("medications.csv", "unknown patient"),
    ("observations.csv", "unknown patient"),
])
def test_bad_row_is_removed_and_logged(rejected, file, rule):
    assert (file, rule) in rejected


def test_nothing_else_was_removed(out):
    assert len((out / "rejected_rows.csv").read_text().splitlines()) == 1 + 9


def test_query_that_singles_out_one_patient_is_refused(out):
    answer = ask(open_database(out), Question(diagnosis="254637007"))
    assert answer.count is None and answer.refused
