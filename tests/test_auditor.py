"""The differencing attack: two harmless-looking questions whose answers together reveal one patient."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cdp.__main__ import app
from cdp.api import create_app
from cdp.guard import TOO_CLOSE, TOO_FEW, Answer, ask
from cdp.database import open_database
from cdp.pipeline import run_pipeline
from cdp.question import Question
from tests.conftest import KEY
from tests.make_data import drug, patient, write_folder

ADULTS, OVER_22 = Question(drug="metformin", min_age=18), Question(drug="metformin", min_age=23)
GROUPS = {"Warfarin": range(0, 15), "Digoxin": range(15, 29), "Aspirin": range(0, 20), "Ibuprofen": range(0, 21),
          "Naproxen": range(0, 9), "Captopril": range(0, 10)}


@pytest.fixture(scope="module", autouse=True)
def database(tmp_path_factory):
    """30 patients take metformin. Patient 0000 started at 22, everyone else at 51. GROUPS lists the other drugs."""
    base = tmp_path_factory.mktemp("auditor")
    ids = [f"{number:04}" for number in range(30)]
    drugs = [drug(i) for i in ids] + [drug(ids[n], name=f"{name} 5 MG Tablet") for name, who in GROUPS.items() for n in who]
    folder = write_folder(base / "data", medications=drugs,
                          patients=[patient(i, birth="1989-06-01" if i == "0000" else "1960-05-01") for i in ids])
    run_pipeline(folder, base / "out", ADULTS, KEY)
    return base / "out"


@pytest.fixture
def con(database):
    con = open_database(database)
    con.execute("delete from private.query_log")
    yield con
    con.close()


@pytest.mark.parametrize("first, second", [(ADULTS, OVER_22), (OVER_22, ADULTS)])
def test_second_question_of_the_attack_is_refused_in_either_order(con, first, second):
    assert ask(con, first).count in (30, 29)
    assert ask(con, second) == Answer(count=None, refused=True)


def test_same_question_again_gets_the_same_answer(con):
    assert ask(con, ADULTS).count == ask(con, ADULTS).count == 30


def test_unrelated_groups_of_almost_the_same_size_are_both_answered(con):
    assert ask(con, Question(drug="warfarin")).count == 15
    assert ask(con, Question(drug="digoxin")).count == 14


@pytest.mark.parametrize("name, answered", [("aspirin", True), ("ibuprofen", False)])
def test_a_difference_of_10_is_fine_but_9_is_not(con, name, answered):
    ask(con, ADULTS)  # 30 patients, against 20 on aspirin and 21 on ibuprofen
    assert (ask(con, Question(drug=name)).count is not None) is answered


def test_refused_questions_do_not_block_later_ones(con):
    assert ask(con, Question(drug="naproxen")).refused
    assert ask(con, Question(drug="captopril")).count == 10


def test_refusal_does_not_say_which_rule_was_broken(con, database):
    con.close()
    questions = {TOO_CLOSE: {"drug": "metformin", "min_age": 23}, TOO_FEW: {"drug": "naproxen"}}
    web = TestClient(create_app(database))
    web.get("/count", params={"drug": "metformin", "min_age": 18})
    replies = [web.get("/count", params=params) for params in questions.values()]
    assert [(reply.status_code, reply.text) for reply in replies] == [(403, '{"detail":"Refused"}')] * 2
    with open_database(database) as con:
        log = con.execute("select decision from private.query_log order by asked_at").fetchall()
    assert log == [("answered",), (TOO_CLOSE,), (TOO_FEW,)]


def test_hospital_sees_the_reason_but_not_the_count_or_the_patients(con, database):
    for question in (ADULTS, OVER_22, Question(drug="naproxen")):
        ask(con, question)
    con.close()
    lines = CliRunner().invoke(app, ["audit-log", "--out", str(database)]).output.splitlines()
    assert [line[21:] for line in lines if line.startswith("20")] == ["count ANSWERED", "count REFUSED", "count REFUSED"]
    assert [line for line in lines if not line.startswith("20")] == [
        '  Question: drug "metformin", min age 18',
        '  Question: drug "metformin", min age 23', f"  Reason: {TOO_CLOSE}",
        '  Question: drug "naproxen"', f"  Reason: {TOO_FEW}",
        "3 questions asked"]


def test_a_question_cannot_add_a_fake_line_to_the_log(con, database):
    ask(con, Question(drug="x\n2026-12-27 10:00:00  ANSWERED\x1b[2J"))
    con.close()
    lines = CliRunner().invoke(app, ["audit-log", "--out", str(database)]).output.splitlines()
    assert len(lines) == 4 and "\x1b" not in "".join(lines)


def test_reading_the_log_does_not_change_it(con, database):
    ask(con, ADULTS)
    con.close()
    first, second = (CliRunner().invoke(app, ["audit-log", "--out", str(database)]) for _ in range(2))
    assert first.exit_code == 0 and first.output == second.output


def test_page_web_and_command_line_share_one_memory(con, database):
    con.close()
    web = TestClient(create_app(database))
    assert web.get("/").status_code == 200
    assert web.get("/count", params={"drug": "metformin", "min_age": 18}).json() == {"patients": 30}
    assert web.get("/count", params={"drug": "metformin", "min_age": 23}).json() == {"detail": "Refused"}
    result = CliRunner().invoke(app, ["count", "--drug", "metformin", "--min-age", "23", "--out", str(database)])
    assert result.output == "REFUSED\n"


def test_asking_both_at_the_same_moment_still_gives_only_one_answer(con, database):
    con.close()
    web = TestClient(create_app(database))
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda age: web.get("/count", params={"drug": "metformin", "min_age": age}).status_code, [18, 23]))
    assert sorted(codes) == [200, 403]


def test_every_question_is_logged_with_its_decision(con):
    for question in (ADULTS, OVER_22, Question(drug="naproxen")):
        ask(con, question)
    log = con.execute("select decision from private.query_log order by asked_at").fetchall()
    assert log == [("answered",), (TOO_CLOSE,), (TOO_FEW,)]
