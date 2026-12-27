"""Compares every output with the real names and numbers in patients.csv.

The hackathon data is never in the repo, so to check it, set CDP_TEST_DATA to its folder. Otherwise that part is skipped.
"""
import os
from pathlib import Path

import pytest

from cdp.database import open_database
from cdp.pipeline import run_pipeline
from cdp.question import DEFAULT_QUESTION, load_question
from tests.conftest import KEY
from tests.find_real_details import find_real_details

BAD_INPUTS = Path(__file__).parent.parent / "examples" / "bad_inputs"
REAL_DATA = os.environ.get("CDP_TEST_DATA")
EXPECTED_COLUMNS = {
    "patients": "patient_id birth_date death_date gender race ethnicity",
    "diagnoses": "patient_id start_date stop_date stop_status age_at_start code description",
    "drugs": "patient_id start_date stop_date stop_status age_at_start code drug",
    "labs": "patient_id date code description value unit",
    "query_log": "asked_at asked_for question decision revealed",
    "rejected_rows": "file line rule reason",
    "rule_report": "step file rule action rows",
}


@pytest.fixture(scope="module", params=[
    pytest.param(BAD_INPUTS, id="bad_inputs"),
    pytest.param(REAL_DATA, id="hackathon_data", marks=pytest.mark.skipif(not REAL_DATA, reason="CDP_TEST_DATA is not set")),
])
def run(request, tmp_path_factory):
    folder, out = Path(request.param), tmp_path_factory.mktemp("out")
    run_pipeline(folder, out, load_question(DEFAULT_QUESTION), KEY)
    return folder, out


def test_no_real_name_or_number_is_in_any_output(run):
    assert find_real_details(*run) == {}


def test_outputs_have_only_the_expected_columns(run):
    with open_database(run[1]) as con:
        columns = con.execute("""select table_name, string_agg(column_name, ' ' order by column_index)
                                 from duckdb_columns() where database_name = 'private' group by 1""").fetchall()
    assert dict(columns) == EXPECTED_COLUMNS


def test_no_output_shows_an_age_over_90(run):
    """90 means "90 or over". A birth date must not show such an age either, at death or today."""
    with open_database(run[1]) as con:
        assert con.execute("""select count(*) from (select age_at_start from private.diagnoses
                              union all select age_at_start from private.drugs) where age_at_start > 90""").fetchone() == (0,)
        assert con.execute("""select count(*) from private.patients
                              where birth_date + interval 90 year <= coalesce(death_date, current_date)""").fetchone() == (0,)


def test_the_search_does_find_a_leak(tmp_path):
    run_pipeline(BAD_INPUTS, tmp_path, load_question(DEFAULT_QUESTION), KEY)
    patients = (BAD_INPUTS / "patients.csv").read_text(encoding="utf-8").splitlines()
    (tmp_path / "leak.csv").write_text(patients[1], encoding="utf-8")
    assert {"Id", "SSN", "FIRST", "LAST", "CITY"} <= set(find_real_details(BAD_INPUTS, tmp_path))
