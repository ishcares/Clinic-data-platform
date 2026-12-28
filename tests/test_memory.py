"""Running the pipeline again must not clear the auditor's memory, or anyone could run it and repeat the attack."""
import duckdb
import pytest
from typer.testing import CliRunner

from cdp.__main__ import app
from cdp.guard import TOO_CLOSE, ask, read_log
from cdp.database import open_database
from cdp.pipeline import run_pipeline
from cdp.question import Question
from tests.conftest import KEY
from tests.make_data import drug, patient, write_folder

ADULTS, OVER_22 = Question(drug="metformin", min_age=18), Question(drug="metformin", min_age=23)
OTHER_KEY = b"another-key-only-for-made-up-data-987654321"


@pytest.fixture
def first_run(tmp_path):
    """30 patients take metformin. Patient 0000 started at 22. The first question of the attack is already answered."""
    ids = [f"{number:04}" for number in range(30)]
    data = write_folder(tmp_path / "data", medications=[drug(i) for i in ids],
                        patients=[patient(i, birth="1989-06-01" if i == "0000" else "1960-05-01") for i in ids])
    run_pipeline(data, tmp_path / "out", ADULTS, KEY)
    with open_database(tmp_path / "out") as con:
        assert ask(con, ADULTS).count == 30
        assert ask(con, OVER_22).refused
    return data, tmp_path / "out"


@pytest.mark.parametrize("key", [KEY, OTHER_KEY])
def test_attack_is_still_refused_after_a_new_run(first_run, key):
    data, out = first_run
    with open_database(out) as con:
        before = read_log(con)
    for _ in range(2):
        run_pipeline(data, out, ADULTS, key)
    with open_database(out) as con:
        assert read_log(con) == before and [decision for *_, decision in before] == ["answered", TOO_CLOSE]
        assert ask(con, OVER_22).refused
        assert ask(con, ADULTS).count == 30


def test_log_from_before_profiles_is_still_remembered(first_run):
    data, out = first_run
    with duckdb.connect(str(out / "private.duckdb")) as con:
        con.execute("alter table query_log drop column asked_for")
        con.execute("alter table query_log drop column revealed")
    with pytest.raises(FileNotFoundError, match="Run the pipeline again"):
        open_database(out)
    run_pipeline(data, out, ADULTS, OTHER_KEY)
    with open_database(out) as con:
        assert ask(con, OVER_22).refused


@pytest.mark.parametrize("asked_for", ["count", "funnel", "profile"])
@pytest.mark.parametrize("decision", ["answered", TOO_CLOSE])
def test_old_question_that_is_no_longer_allowed_does_not_stop_a_new_run(first_run, asked_for, decision):
    data, out = first_run
    with open_database(out) as con:
        con.execute("insert into private.query_log values (now()::timestamp, ?, ?, ?, [])",
                    [asked_for, '{"drug": "metformin", "lab": "4548-4", "above": 5.7, "below": 5.0}', decision])
        before = len(read_log(con))
    run_pipeline(data, out, ADULTS, KEY)
    with open_database(out) as con:
        assert len(read_log(con)) == before and ask(con, OVER_22).refused


def test_attack_through_the_run_command_is_refused(first_run, tmp_path, monkeypatch):
    data, out = first_run
    monkeypatch.setenv("CDP_SECRET_KEY", OTHER_KEY.decode())
    (tmp_path / "attack.toml").write_text('drug = "metformin"\nmin_age = 23\n')
    result = CliRunner().invoke(app, ["run", "--data", str(data), "--out", str(out), "--question", str(tmp_path / "attack.toml")])
    assert "\nREFUSED\n" in result.output and "ANSWER" not in result.output and "answer: refused" in result.output


def test_failed_run_keeps_the_old_database_and_its_memory(first_run, tmp_path):
    _, out = first_run
    with pytest.raises(Exception):
        run_pipeline(tmp_path / "no such folder", out, ADULTS, KEY)
    with open_database(out) as con:
        assert ask(con, OVER_22).refused


def test_new_run_replaces_a_database_from_before_the_auditor(first_run):
    data, out = first_run
    with duckdb.connect(str(out / "private.duckdb")) as con:
        con.execute("drop table query_log")
    run_pipeline(data, out, ADULTS, KEY)
    with open_database(out) as con:
        assert read_log(con) == []
