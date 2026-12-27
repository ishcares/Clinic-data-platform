import pytest
from fastapi.testclient import TestClient

from cdp.api import create_app


@pytest.fixture
def web(out):
    return TestClient(create_app(out))


def test_answer_is_only_a_count(web):
    response = web.get("/count", params={"drug": "metformin"})
    assert (response.status_code, response.json()) == (200, {"patients": 10})


def test_small_count_is_refused_without_the_number(web):
    response = web.get("/count", params={"diagnosis": "44054006"})
    assert (response.status_code, response.json()) == (403, {"detail": "Refused: fewer than 10 patients match"})


@pytest.mark.parametrize("params", [{}, {"drug": "metformin", "abov": "5.7"}, {"drug": "metformin", "min_age": "x"},
                                    {"drug": "metformin", "above": "5.7"}])
def test_unclear_questions_are_refused(web, params):
    assert web.get("/count", params=params).status_code == 422


@pytest.mark.parametrize("path", ["/", "/patients", "/labs", "/private.duckdb"])
def test_there_is_no_page_that_shows_records(web, path):
    assert web.get(path).status_code == 404


def test_server_does_not_start_without_a_database(tmp_path):
    with pytest.raises(FileNotFoundError):
        create_app(tmp_path)
