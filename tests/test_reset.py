"""audit-reset is for demos: the auditor forgets, but the log does not."""
import shutil

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cdp.__main__ import app
from cdp.api import create_app
from cdp.database import open_database
from cdp.guard import ask, read_log
from cdp.pipeline import run_pipeline
from cdp.question import Question
from tests.conftest import KEY
from tests.make_data import drug, patient, write_folder

ADULTS, OVER_22 = Question(drug="metformin", min_age=18), Question(drug="metformin", min_age=23)


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    """30 patients take metformin. Patient 0000 started at 22."""
    base, ids = tmp_path_factory.mktemp("reset"), [f"{number:04}" for number in range(30)]
    data = write_folder(base / "data", medications=[drug(i) for i in ids],
                        patients=[patient(i, birth="1989-06-01" if i == "0000" else "1960-05-01") for i in ids])
    run_pipeline(data, base / "out", ADULTS, KEY)
    return base


@pytest.fixture
def out(finished, tmp_path):
    """The attack is already refused."""
    out = shutil.copytree(finished / "out", tmp_path / "out")
    assert count(out, ADULTS).count == 30 and count(out, OVER_22).refused
    return out


def count(out, question):
    with open_database(out) as con:
        return ask(con, question)


def cli(*words, out, typed=None):
    return CliRunner().invoke(app, [*words, "--out", str(out)], input=typed)


def test_reset_forgets_earlier_answers_and_then_protects_again(out):
    assert cli("audit-reset", "--yes", out=out).exit_code == 0
    assert count(out, OVER_22).count == 29
    assert count(out, ADULTS).refused


def test_reset_is_logged_and_the_old_entries_stay(out):
    cli("audit-reset", "--yes", out=out)
    lines = cli("audit-log", out=out).output.splitlines()
    assert [line[21:] for line in lines if line.startswith("20")] == [
        "count ANSWERED", "count REFUSED", "MEMORY CLEARED with audit-reset"]
    assert lines[-1] == "2 questions asked"


@pytest.mark.parametrize("typed", ["n\n", "\n", ""])
def test_reset_does_nothing_without_a_clear_yes(out, typed):
    assert cli("audit-reset", out=out, typed=typed).exit_code == 1
    assert count(out, OVER_22).refused


def test_reset_works_after_a_typed_yes(out):
    assert cli("audit-reset", out=out, typed="y\n").exit_code == 0
    assert count(out, OVER_22).count == 29


def test_new_run_keeps_the_reset_and_what_was_asked_after_it(finished, out):
    cli("audit-reset", "--yes", out=out)
    run_pipeline(finished / "data", out, ADULTS, b"another-key-only-for-made-up-data-987654321")
    with open_database(out) as con:
        assert [asked_for for _, asked_for, _, _ in read_log(con)] == ["count", "count", "reset"]
    assert count(out, OVER_22).count == 29
    run_pipeline(finished / "data", out, ADULTS, KEY)
    assert count(out, ADULTS).refused


def test_reset_does_not_depend_on_the_clock(out):
    """If the computer's clock is turned back, answers given after the reset must still be remembered."""
    cli("audit-reset", "--yes", out=out)
    with open_database(out) as con:
        con.execute("update private.query_log set asked_at = '2030-01-01' where asked_for = 'reset'")
    assert count(out, OVER_22).count == 29
    assert count(out, ADULTS).refused


def test_reset_is_not_on_the_web(out):
    web = TestClient(create_app(out))
    assert all(web.request(method, "/audit-reset").status_code == 404 for method in ("GET", "POST", "DELETE"))
    assert "reset" not in web.get("/").text.lower() + web.get("/openapi.json").text.lower()
    assert count(out, OVER_22).refused
