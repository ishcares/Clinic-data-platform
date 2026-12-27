import duckdb
import pytest

from cdp.ingest import BadFolder, load_folder
from tests.make_data import lab, patient, write_folder


@pytest.fixture
def con():
    return duckdb.connect()


def rejected(con):
    return con.execute("select file, line, rule from rejected_rows order by line").fetchall()


def test_values_are_kept_exactly_as_written(con, tmp_path):
    load_folder(con, write_folder(tmp_path, observations=[lab("0001", value="6.50")]))
    assert con.execute("select PATIENT, VALUE from raw.observations").fetchall() == [("0001", "6.50")]


def test_blank_values_become_null(con, tmp_path):
    load_folder(con, write_folder(tmp_path, observations=[lab("0001", unit="  ")]))
    assert con.execute("select UNITS from raw.observations").fetchone() == (None,)


def test_broken_lines_are_logged_and_good_lines_keep_their_real_line_number(con, tmp_path):
    rows = [lab("0001"), "too,few", lab("0002"), lab("0003") + ",extra,columns", "too,few", lab("0004")]
    load_folder(con, write_folder(tmp_path, observations=rows))
    assert rejected(con) == [("observations.csv", line, "broken line") for line in (3, 5, 6)]
    kept = con.execute("select PATIENT, line from raw.observations order by line").fetchall()
    assert kept == [("0001", 2), ("0002", 4), ("0004", 7)]


def test_blank_lines_and_bad_characters_are_logged(con, tmp_path):
    folder = write_folder(tmp_path, observations=[lab("0001"), "", lab("0002").replace("Test", "T@st"), lab("0003")])
    path = folder / "observations.csv"
    path.write_bytes(path.read_bytes().replace(b"@", b"\xe9"))
    load_folder(con, folder)
    assert rejected(con) == [("observations.csv", 3, "blank line"), ("observations.csv", 4, "broken line")]
    assert con.execute("select PATIENT, line from raw.observations order by line").fetchall() == [("0001", 2), ("0003", 5)]


def test_unclosed_quote_stops_instead_of_losing_the_rows_after_it(con, tmp_path):
    rows = [lab("0001"), lab("0002").replace("Test lab", '"Test lab'), lab("0003"), lab("0004")]
    with pytest.raises(BadFolder, match="2 lines were lost after line 3"):
        load_folder(con, write_folder(tmp_path, observations=rows))


def test_log_never_contains_the_row_itself(con, tmp_path):
    load_folder(con, write_folder(tmp_path, patients=[patient("0001"), patient("0002") + ",extra"]))
    log = str(con.execute("select * from rejected_rows").fetchall())
    assert "patients.csv" in log
    assert "Testlast" not in log and "999-00" not in log


def test_missing_file_stops_with_a_clear_message(con, tmp_path):
    folder = write_folder(tmp_path)
    (folder / "medications.csv").unlink()
    with pytest.raises(BadFolder, match="medications.csv is missing"):
        load_folder(con, folder)


def test_missing_column_stops_with_a_clear_message(con, tmp_path):
    folder = write_folder(tmp_path)
    (folder / "conditions.csv").write_text("START,STOP,PATIENT,DESCRIPTION\n", encoding="utf-8")
    with pytest.raises(BadFolder, match="missing columns: CODE"):
        load_folder(con, folder)
