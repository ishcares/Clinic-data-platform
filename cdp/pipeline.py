"""Runs the steps in order. Only the private database and the two reports are written to disk."""
from pathlib import Path

import duckdb

from cdp.guard import copy_log, create_log, has_log
from cdp.ingest import load_folder
from cdp.normalize import normalize
from cdp.privacy import build_private_tables
from cdp.question import Question, matching_patients

DATABASE = "private.duckdb"
REPORTS = {"rule_report": "step", "rejected_rows": "file, line"}


class AnswerChanged(Exception):
    """Making the data private changed the answer, so the output cannot be trusted."""


def run_pipeline(data: Path, out: Path, question: Question, key: bytes) -> None:
    out.mkdir(parents=True, exist_ok=True)
    unfinished = out / f"{DATABASE}.unfinished"
    unfinished.unlink(missing_ok=True)
    con = duckdb.connect()  # in memory, so real names and IDs are never saved to disk
    try:
        load_folder(con, data)
        normalize(con)
        attach(con, unfinished)
        build_private_tables(con, key)
        check_same_patients(con, question)
        save_reports(con, out)
        create_log(con)
        if (out / DATABASE).is_file():
            attach(con, out / DATABASE, "previous")
            if has_log(con, "previous"):
                copy_log(con, "previous")
            con.execute("detach previous")
        con.execute("detach private")
    finally:
        con.close()
    unfinished.replace(out / DATABASE)  # a failed run never replaces the last good database


def check_same_patients(con: duckdb.DuckDBPyConnection, question: Question) -> None:
    """The same patients must match before and after the IDs and dates are changed."""
    before = matching_patients(con, question, schema="clean")
    after = matching_patients(con, question, schema="private")
    fake_ids = dict(con.execute("select real_id, fake_id from id_map").fetchall())
    if {fake_ids[patient] for patient in before} != after:
        raise AnswerChanged("the matching patients are not the same before and after date shifting")


def save_reports(con: duckdb.DuckDBPyConnection, out: Path) -> None:
    for table, order in REPORTS.items():
        con.execute(f"create table private.{table} as select * from {table} order by {order}")
        con.table(f"private.{table}").write_csv(str(out / f"{table}.csv"))


def open_database(out: Path) -> duckdb.DuckDBPyConnection:
    path = out / DATABASE
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found. Run the pipeline first")
    con = duckdb.connect()
    attach(con, path)
    if not has_log(con, "private"):
        raise FileNotFoundError(f"{path} was made by an older version. Run the pipeline again")
    return con


def attach(con: duckdb.DuckDBPyConnection, path: Path, name: str = "private") -> None:
    con.execute(f"attach '{str(path).replace(chr(39), chr(39) * 2)}' as {name}")
