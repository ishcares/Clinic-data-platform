import pytest
from typer.testing import CliRunner

from cdp.__main__ import app
from cdp.guard import ask
from cdp.pipeline import open_database, run_pipeline
from cdp.question import Question
from tests.make_data import condition, drug, lab, patient, write_folder

KEY = b"test-key-only-for-made-up-data-0123456789"
IDS = [f"{number:04}" for number in range(1, 21)]
METFORMIN = Question(drug="metformin")


@pytest.fixture
def out(tmp_path):
    """20 patients: 10 take metformin, 9 have diabetes, and nobody has an HbA1c above 9."""
    folder = write_folder(tmp_path / "data", patients=[patient(i) for i in IDS],
                          medications=[drug(i) for i in IDS[:10]], conditions=[condition(i) for i in IDS[:9]],
                          observations=[lab(i) for i in IDS])
    run_pipeline(folder, tmp_path / "out", METFORMIN, KEY)
    return tmp_path / "out"


def test_ten_patients_is_answered(out):
    assert ask(open_database(out), METFORMIN).count == 10


def test_nine_and_zero_are_refused_with_the_same_words(out):
    con = open_database(out)
    nine, zero = ask(con, Question(diagnosis="44054006")), ask(con, Question(lab="4548-4", above=9))
    assert nine.count is None and zero.count is None
    assert nine.refused == zero.refused == "fewer than 10 patients match"


def test_count_command_shows_a_number_or_a_refusal_and_nothing_else(out):
    run = lambda *options: CliRunner().invoke(app, ["count", *options, "--out", str(out)])
    assert run("--drug", "metformin").output == "ANSWER: 10 patients\n"
    assert run("--diagnosis", "44054006").output == "REFUSED: fewer than 10 patients match\n"


@pytest.mark.parametrize("drug_name", ["%%%", "___", "x' or '1'='1"])
def test_wildcards_and_sql_in_a_drug_name_match_nobody(out, drug_name):
    assert ask(open_database(out), Question(drug=drug_name)).refused


def test_run_command_also_refuses_a_small_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("CDP_SECRET_KEY", KEY.decode())
    folder = write_folder(tmp_path / "data", patients=[patient("0001")], conditions=[condition("0001")],
                          medications=[drug("0001")], observations=[lab("0001")])
    result = CliRunner().invoke(app, ["run", "--data", str(folder), "--out", str(tmp_path / "out")])
    assert result.exit_code == 0
    assert "REFUSED: fewer than 10 patients match" in result.output and "ANSWER" not in result.output
