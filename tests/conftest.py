import shutil

import pytest

from cdp.pipeline import run_pipeline
from cdp.question import Question
from tests.make_data import condition, drug, lab, patient, write_folder

KEY = b"test-key-only-for-made-up-data-0123456789"


@pytest.fixture(scope="session")
def finished_run(tmp_path_factory):
    """20 patients: 10 take metformin, 9 have diabetes, and nobody has an HbA1c above 9."""
    ids = [f"{number:04}" for number in range(1, 21)]
    base = tmp_path_factory.mktemp("finished_run")
    folder = write_folder(base / "data", patients=[patient(i) for i in ids],
                          medications=[drug(i) for i in ids[:10]], conditions=[condition(i) for i in ids[:9]],
                          observations=[lab(i) for i in ids])
    run_pipeline(folder, base / "out", Question(drug="metformin"), KEY)
    return base / "out"


@pytest.fixture
def out(finished_run, tmp_path):
    """A fresh copy for each test, so no test sees what another one asked."""
    return shutil.copytree(finished_run, tmp_path / "out")
