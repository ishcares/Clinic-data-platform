"""Each line of the trust report must fail when its promise is broken, or a pass would mean nothing."""
import pytest
from typer.testing import CliRunner

import cdp.guard
import cdp.pipeline
import cdp.trust
from cdp.__main__ import app
from cdp.database import open_database
from cdp.guard import read_log
from cdp.privacy import build_private_tables
from cdp.question import Question
from tests.conftest import KEY
from tests.make_data import condition, drug, lab, patient, write_folder

ADULTS = Question(drug="metformin", min_age=18)
IDS = [f"{number:04}" for number in range(1, 13)]
NAMES = ["Research answer", "Leak scan", "Dates", "Ages 90 and over", "Rejected rows", "Two-question attack",
         "Counts under 10"]


@pytest.fixture
def folder(tmp_path):
    """12 patients take metformin, and only the first is under 23. One patient has a rare diagnosis."""
    births = {"0001": "1992-01-01"}
    return write_folder(tmp_path / "data", patients=[patient(i, birth=births.get(i, "1960-05-01")) for i in IDS],
                        medications=[drug(i) for i in IDS], conditions=[condition("0001")],
                        observations=[lab(i) for i in IDS] + [lab("unknown")])


def report(folder, out, question=ADULTS):
    return {check.name: check for check in cdp.pipeline.run_pipeline(folder, out, question, KEY)}


def failed(checks):
    return [name for name, check in checks.items() if check.passed is not True]


def test_every_check_passes_on_good_output(folder, tmp_path):
    checks = report(folder, tmp_path / "out")
    assert list(checks) == NAMES and failed(checks) == []
    assert "age 21+ was refused" in checks["Two-question attack"].detail
    assert checks["Rejected rows"].detail == "1 logged with a reason, 0 dropped silently"


def test_the_checks_leave_no_trace_in_the_question_log(folder, tmp_path):
    report(folder, tmp_path / "out")
    with open_database(tmp_path / "out") as con:
        assert read_log(con) == []


@pytest.mark.parametrize("damage, line", [
    ("update private.diagnoses set description = 'Seen by Testlast0001, Testfirst0001'", "Leak scan"),
    ("update private.diagnoses set code = '999-00-0001'", "Leak scan"),
    ("update private.labs set date = date + 1", "Dates"),
    ("update private.patients set death_date = null, birth_date = null", "Dates"),
    ("update private.drugs set age_at_start = 95", "Ages 90 and over"),
    ("update private.patients set birth_date = '1901-01-01'", "Ages 90 and over"),
    ("delete from private.labs where rowid = 0", "Rejected rows"),
    ("update rejected_rows set reason = ''", "Rejected rows"),
])
def test_a_broken_promise_fails_its_line(folder, tmp_path, monkeypatch, damage, line):
    def build_and_damage(con, key):
        build_private_tables(con, key)
        con.execute(damage)
    monkeypatch.setattr(cdp.pipeline, "build_private_tables", build_and_damage)
    assert line in failed(report(folder, tmp_path / "out"))


def test_an_answer_that_depends_on_the_key_fails(folder, tmp_path, monkeypatch):
    def lose_a_patient(con, key):
        build_private_tables(con, key)
        con.execute("delete from private.drugs where rowid = 0")
    monkeypatch.setattr(cdp.trust, "build_private_tables", lose_a_patient)
    assert "Research answer" in failed(report(folder, tmp_path / "out"))


def test_an_auditor_that_never_refuses_fails(folder, tmp_path, monkeypatch):
    monkeypatch.setattr(cdp.guard, "reason_to_refuse", lambda *_, **__: None)
    assert failed(report(folder, tmp_path / "out")) == ["Two-question attack", "Counts under 10"]


def test_a_check_with_nothing_to_test_is_not_a_pass(tmp_path):
    folder = write_folder(tmp_path / "data", patients=[patient(i) for i in IDS], medications=[drug(i) for i in IDS])
    checks = report(folder, tmp_path / "out")
    assert checks["Two-question attack"].passed is None and checks["Counts under 10"].passed is None


def test_command_prints_the_report_and_stops_if_a_line_fails(folder, tmp_path, monkeypatch):
    monkeypatch.setenv("CDP_SECRET_KEY", KEY.decode())
    settings = tmp_path / "question.toml"
    settings.write_text('drug = "metformin"\nmin_age = 18', encoding="utf-8")
    command = ["run", "--data", str(folder), "--out", str(tmp_path / "out"), "--question", str(settings)]
    good = CliRunner().invoke(app, command)
    assert good.exit_code == 0 and "✅ Research answer: 12, same patients with a second secret key" in good.output
    monkeypatch.setattr(cdp.guard, "reason_to_refuse", lambda *_, **__: None)
    bad = CliRunner().invoke(app, command)
    assert bad.exit_code == 1 and "❌ Counts under 10" in bad.output and "Do not share this output" in bad.output


def test_a_refused_answer_is_not_shown_in_the_report(tmp_path, monkeypatch):
    monkeypatch.setenv("CDP_SECRET_KEY", KEY.decode())
    folder = write_folder(tmp_path / "data", patients=[patient("0001")], medications=[drug("0001")])
    settings = tmp_path / "question.toml"
    settings.write_text('drug = "metformin"', encoding="utf-8")
    result = CliRunner().invoke(app, ["run", "--data", str(folder), "--out", str(tmp_path / "out"), "--question", str(settings)])
    assert "Research answer: refused, same patients" in result.output
