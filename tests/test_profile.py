"""V2: a cohort profile shows wide bands and one median, and never lets anyone work out a small group."""
import shutil

import duckdb
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cdp.__main__ import app
from cdp.api import create_app
from cdp.database import open_database
from cdp.guard import ask
from cdp.pipeline import run_pipeline
from cdp.profile import AGE_BANDS, ProfileQuestion, ask_profile, bands_to_hide, lab_bands, revealed_groups, split
from cdp.question import Question
from tests.conftest import KEY
from tests.make_data import condition, drug, lab, patient, write_folder

COHORT = dict(drug="metformin", lab="4548-4", above=5.7, lab_timing="after", min_age=18)
OPTIONS = ["--drug", "metformin", "--lab", "4548-4", "--above", "5.7", "--lab-timing", "after", "--min-age", "18"]
IDS = [f"{number:04}" for number in range(40)]
# All start metformin on 2012-01-01: 14 patients aged 31, 20 aged 51 and 6 aged 71.
BIRTHS = ["1980-06-01"] * 14 + ["1960-06-01"] * 20 + ["1940-06-01"] * 6
# 29 patients in the lowest lab band, 5 in the middle and 6 at the top.
HIGHEST = ["6.4"] * 29 + ["7.9"] * 5 + ["8.0"] * 6


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    """Patients 0000 to 0024 are women. 9 patients have the diagnosis."""
    base = tmp_path_factory.mktemp("profile")
    data = write_folder(
        base / "data",
        patients=[patient(i, birth, "F" if n < 25 else "M") for n, (i, birth) in enumerate(zip(IDS, BIRTHS))],
        medications=[drug(i) for i in IDS], conditions=[condition(i) for i in IDS[:9]],
        # 9.9 is before the start day and 5.0 is not above 5.7, so neither may count.
        observations=[row for i, value in zip(IDS, HIGHEST) for row in (
            lab(i, "9.9", date="2011-01-01T09:00:00Z"), lab(i, "5.0", date="2012-06-01T09:00:00Z"),
            lab(i, "5.8", date="2014-01-01T09:00:00Z"), lab(i, value, date="2016-01-01T09:00:00Z"))])
    run_pipeline(data, base / "out", Question(**COHORT), KEY)
    return base


@pytest.fixture
def out(finished, tmp_path):
    return shutil.copytree(finished / "out", tmp_path / "out")


def test_profile_shows_bands_and_hides_what_could_be_worked_out(out):
    found = ask_profile(out, ProfileQuestion(**COHORT))
    assert found.patients == 40
    # Only 6 are aged 60-79. The next smallest band is hidden too, or 40 - 14 - 20 would show the 6.
    assert found.age_on_start_day == {"18-39": "suppressed", "40-59": 20, "60-79": "suppressed", "80+": 0}
    assert found.gender == {"F": 25, "M": 15}
    # 5 and 6 are hidden. Together they are 11, so the 29 can be shown.
    assert found.highest_lab_value == {"5.8-6.4": 29, "6.5-7.9": "suppressed", "8.0+": "suppressed"}
    assert found.median_years_to_first_lab == 2.0


@pytest.mark.parametrize("sizes, hidden", [
    ([12, 20], []), ([10, 10], []), ([9, 10], [9, 10]), ([6, 14, 20], [6, 14]), ([5, 6, 55], [5, 6]),
    ([59, 5, 2], [2, 5, 59]),  # the research question: 5 + 2 is still under 10, so 59 has to go too
    ([30, 0, 36], []), ([3, 0, 30], [3, 30]), ([4, 4, 4, 30], [4, 4, 4])])
def test_hidden_patients_always_add_up_to_at_least_10(sizes, hidden):
    bands = {str(n): {f"{n}-{i}" for i in range(size)} for n, size in enumerate(sizes)}
    assert sorted(len(bands[name]) for name in bands_to_hide(bands)) == sorted(hidden)
    assert all(len(group) >= 10 for group in revealed_groups(bands))


def test_visible_bands_added_together_count_as_revealed():
    first, second, third = ({f"{name}-{i}" for i in range(12)} for name in "abc")
    assert first | second in revealed_groups({"18-39": first, "40-59": second, "60-79": third})


@pytest.mark.parametrize("bands, values, expected", [
    (AGE_BANDS, [17, 18, 39, 40, 59, 60, 79, 80, 104], ["under 18", "18-39", "18-39", "40-59", "40-59", "60-79", "60-79", "80+", "80+"]),
    (lab_bands("4548-4"), [5.7, 5.8, 6.4, 6.45, 6.5, 7.9, 8.0, 14.0],
     ["5.7 or lower", "5.8-6.4", "5.8-6.4", "5.8-6.4", "6.5-7.9", "6.5-7.9", "8.0+", "8.0+"])])
def test_band_edges(bands, values, expected):
    found = split(bands, dict(enumerate(values)), limit=None)
    assert [name for n in range(len(values)) for name, patients in found.items() if n in patients] == expected


def test_same_profile_again_gives_the_same_answer(out):
    first = ask_profile(out, ProfileQuestion(**COHORT))
    assert first is not None and ask_profile(out, ProfileQuestion(**COHORT)) == first


def test_profile_and_count_cannot_be_combined_in_either_order(out, tmp_path):
    """26 patients are aged 40 or over, and the profile shows 20 aged 40-59. Together they reveal the hidden 6."""
    copy = shutil.copytree(out, tmp_path / "copy")
    over_40 = Question(**{**COHORT, "min_age": 40})
    assert ask_profile(out, ProfileQuestion(**COHORT))
    with open_database(out) as con:
        assert ask(con, over_40).refused
    with open_database(copy) as con:
        assert ask(con, over_40).count == 26
    assert ask_profile(copy, ProfileQuestion(**COHORT)) is None


def test_auditor_remembers_a_profile_after_a_new_run(finished, out):
    ask_profile(out, ProfileQuestion(**COHORT))
    run_pipeline(finished / "data", out, Question(**COHORT), b"another-key-only-for-made-up-data-987654321")
    with open_database(out) as con:
        assert ask(con, Question(**{**COHORT, "min_age": 40})).refused
    assert ask_profile(out, ProfileQuestion(**COHORT))


def test_small_cohort_is_refused_everywhere_with_the_same_words(out):
    web = TestClient(create_app(out))
    for params in ({"diagnosis": "44054006"}, {"drug": "nosuchdrug"}, {**COHORT, "drug": "nosuchdrug"}):
        response = web.get("/profile", params=params)
        assert (response.status_code, response.json()) == (403, {"detail": "Refused"})
        options = [word for name, value in params.items() for word in (f"--{name.replace('_', '-')}", str(value))]
        assert CliRunner().invoke(app, ["profile", *options, "--out", str(out)]).output == "REFUSED\n"


def test_the_whole_output_is_known_so_no_id_name_date_or_exact_age_can_hide_in_it(out):
    assert CliRunner().invoke(app, ["profile", *OPTIONS, "--out", str(out)]).output.splitlines() == [
        "PROFILE of 40 patients",
        "Age on the start day", "  18-39         suppressed", "  40-59                 20",
        "  60-79         suppressed", "  80+                    0",
        "Gender", "  F                     25", "  M                     15",
        "Highest matching lab value after the start day", "  5.8-6.4               29",
        "  6.5-7.9       suppressed", "  8.0+          suppressed",
        "Median years from the start day to the first matching lab test: 2.0"]
    assert TestClient(create_app(out)).get("/profile", params=COHORT).json() == {
        "patients": 40, "gender": {"F": 25, "M": 15}, "median_years_to_first_lab": 2.0,
        "age_on_start_day": {"18-39": "suppressed", "40-59": 20, "60-79": "suppressed", "80+": 0},
        "highest_lab_value": {"5.8-6.4": 29, "6.5-7.9": "suppressed", "8.0+": "suppressed"}}


def test_without_a_lab_after_the_start_day_there_is_no_lab_section(out):
    found = ask_profile(out, ProfileQuestion(drug="metformin"))
    assert found.highest_lab_value is None and found.median_years_to_first_lab is None
    assert "under 18" in found.age_on_start_day


@pytest.mark.parametrize("params", [{"lab": "4548-4"}, {"drug": "metformin", "abov": "5"}, {}])
def test_profile_needs_a_clear_question_with_a_start_day(out, params):
    assert TestClient(create_app(out)).get("/profile", params=params).status_code == 422


def test_profile_is_calculated_with_a_read_only_database(out):
    with open_database(out, read_only=True) as con, pytest.raises(duckdb.InvalidInputException):
        con.execute("delete from private.patients")


def test_hospital_log_shows_a_profile_as_one_question(out):
    ask_profile(out, ProfileQuestion(**COHORT))
    lines = CliRunner().invoke(app, ["audit-log", "--out", str(out)]).output.splitlines()
    assert lines[0].endswith("  profile ANSWERED") and lines[-1] == "1 questions asked"
