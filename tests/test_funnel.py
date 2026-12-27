"""The feasibility funnel: helps researchers see where patients drop off, without exact numbers or small groups."""
import re
import shutil

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cdp.__main__ import app
from cdp.api import create_app
from cdp.database import open_database
from cdp.funnel import HIDDEN, NOT_SHARED, ask_funnel, build_steps, split_into_rules
from cdp.guard import TOO_CLOSE, ask, read_log, rounded
from cdp.pipeline import run_pipeline
from cdp.question import DEFAULT_QUESTION, Question, load_question
from tests.conftest import KEY
from tests.make_data import condition, drug, lab, patient, write_folder

IDS = [f"{number:04}" for number in range(124)]
AGED = dict(diagnosis="44054006", drug="metformin")
ADULTS, OVER_22, OVER_24 = (Question(**AGED, min_age=age) for age in (18, 23, 25))
FULL = Question(**AGED, min_age=18, lab="4548-4", above=5.7, lab_timing="after")


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    """124 patients have diabetes and 104 of them take metformin.

    At the start 4 of the 104 are aged 17, 4 are 20, 2 are 24 and 94 are 51. So 100 are 18+, 96 are 23+ and 94 are 25+.
    36 adults have a high HbA1c later.
    """
    base = tmp_path_factory.mktemp("funnel")
    births = ["1994-06-01"] * 4 + ["1991-06-01"] * 4 + ["1987-06-01"] * 2 + ["1960-06-01"] * 114
    data = write_folder(base / "data", patients=[patient(i, birth) for i, birth in zip(IDS, births)],
                        conditions=[condition(i) for i in IDS], medications=[drug(i) for i in IDS[:104]],
                        observations=[lab(i) for i in IDS[60:96]])
    run_pipeline(data, base / "out", FULL, KEY)
    return base


@pytest.fixture
def out(finished, tmp_path):
    return shutil.copytree(finished / "out", tmp_path / "out")


def count(out, question):
    with open_database(out) as con:
        return ask(con, question)


def shown(steps):
    return [(step.patients, step.drop, step.biggest_drop) for step in steps]


def test_research_question_funnel():
    """The real sizes, already checked by hand: 382, 215, 215 and 66."""
    labels = [label for label, _ in split_into_rules(load_question(DEFAULT_QUESTION))]
    steps = build_steps(labels, [382, 215, 215, 66])
    assert [step.rule for step in steps] == ["Diabetes (44054006)", "+ took metformin", "+ aged 18+ at start",
                                             "+ HbA1c % (4548-4) above 5.7 after the start day"]
    assert shown(steps) == [("about 380", None, False), ("about 220", "about 160", True),
                            ("about 220", "no change", False), ("about 70", "about 150", False)]


def test_whole_output_is_known_so_no_exact_count_id_name_or_date_can_hide_in_it(out):
    options = "--diagnosis 44054006 --drug metformin --min-age 18 --lab 4548-4 --above 5.7 --lab-timing after".split()
    output = CliRunner().invoke(app, ["funnel", *options, "--out", str(out)]).output
    assert [re.sub(" {2,}", "  ", line) for line in output.splitlines()] == [
        "Counts are rounded to the nearest 10",
        "Diabetes (44054006)  about 120",
        "+ took metformin  about 100  (drop: about 20)",
        f"+ aged 18+ at start  about 100  (drop: {HIDDEN})",
        "+ HbA1c % (4548-4) above 5.7 after the start day  about 40  (drop: about 60)  <- biggest drop"]
    web = TestClient(create_app(out)).get("/funnel", params=FULL.model_dump(exclude_none=True))
    assert web.status_code == 200 and [step["about"] for step in web.json()] == [120, 100, 100, 40]
    assert not re.search(r"\b(124|104|36|64)\b", web.text)


@pytest.mark.parametrize("size, expected", [(0, None), (9, None), (10, 10), (14, 10), (15, 20), (65, 70), (66, 70), (215, 220)])
def test_rounding(size, expected):
    assert rounded(size) == expected


@pytest.mark.parametrize("sizes, expected", [
    ([50, 41], [("about 50", None, False), ("about 40", HIDDEN, False)]),
    ([50, 40], [("about 50", None, False), ("about 40", "about 10", True)]),
    ([50, 50], [("about 50", None, False), ("about 50", "no change", False)]),
    # Nothing next to a hidden step may help to work out its size.
    ([12, 4], [("about 10", None, False), (HIDDEN, "hidden to protect privacy", True)]),
    ([12, 0], [("about 10", None, False), (HIDDEN, "hidden to protect privacy", True)]),
    ([50, 5, 5], [("about 50", None, False), (HIDDEN, "hidden to protect privacy", True), (HIDDEN, "hidden to protect privacy", False)])])
def test_small_steps_and_small_drops_are_hidden(sizes, expected):
    assert shown(build_steps(["rule"] * len(sizes), sizes)) == expected


@pytest.mark.parametrize("first, second", [(ADULTS, OVER_22), (OVER_22, ADULTS)])
def test_96_and_100_look_the_same_so_both_are_answered(out, first, second):
    one, two = ask_funnel(out, first), ask_funnel(out, second)
    assert one[-1].patients == two[-1].patients == "about 100"
    assert shown(one) == shown(two)


def test_close_groups_that_would_show_different_numbers_are_refused(out):
    assert ask_funnel(out, OVER_22)[-1].about == 100
    assert ask_funnel(out, OVER_24) is None  # 94 would show as 90, and only 2 patients are different


def test_exact_count_and_funnel_cannot_be_combined_in_either_order(out, tmp_path):
    copy = shutil.copytree(out, tmp_path / "copy")
    assert count(out, ADULTS).count == 100
    assert ask_funnel(out, OVER_22) is None
    assert ask_funnel(copy, OVER_22)
    assert count(copy, ADULTS).refused


def test_a_rounded_answer_does_not_make_the_exact_count_safe(out):
    assert ask_funnel(out, OVER_22) and ask_funnel(out, ADULTS)
    assert count(out, ADULTS).refused  # exactly 100, next to "about 100" for the 96


@pytest.mark.parametrize("new_run", [False, True])
def test_auditor_remembers_every_step_not_only_the_last(finished, out, new_run):
    """The steps are 124, 104, 100 and 36 patients. An exact count of the 100 is too close to the 104."""
    ask_funnel(out, FULL)
    if new_run:
        run_pipeline(finished / "data", out, FULL, b"another-key-only-for-made-up-data-987654321")
    assert count(out, ADULTS).refused


def test_final_exact_count_still_works_after_its_own_funnel(out):
    assert ask_funnel(out, FULL)
    assert count(out, FULL).count == 36
    assert ask_funnel(out, FULL)


def test_refusal_is_always_the_same_sentence_and_only_the_hospital_sees_why(out):
    count(out, ADULTS)
    reply = TestClient(create_app(out)).get("/funnel", params=OVER_22.model_dump(exclude_none=True))
    assert (reply.status_code, reply.json()) == (403, {"detail": NOT_SHARED})
    options = "--diagnosis 44054006 --drug metformin --min-age 23".split()
    assert CliRunner().invoke(app, ["funnel", *options, "--out", str(out)]).output == f"{NOT_SHARED}\n"
    with open_database(out) as con:
        assert [(asked_for, decision) for _, asked_for, _, decision in read_log(con)] == [
            ("count", "answered"), ("funnel", TOO_CLOSE), ("funnel", TOO_CLOSE)]


def test_funnel_is_remembered_after_a_new_run(finished, out):
    ask_funnel(out, OVER_22)
    run_pipeline(finished / "data", out, FULL, b"another-key-only-for-made-up-data-987654321")
    assert count(out, ADULTS).refused
    assert ask_funnel(out, ADULTS)[-1].about == 100


def test_unknown_code_is_not_given_a_name(out):
    """A name taken from the data would show that at least one patient has the code."""
    assert ask_funnel(out, Question(diagnosis="254637007"))[0].model_dump(include={"rule", "patients"}) == {
        "rule": "diagnosis 254637007", "patients": HIDDEN}
