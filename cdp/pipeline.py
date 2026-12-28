"""Runs the steps in order. Only the private database and the two reports are written to disk."""
import json
from pathlib import Path

import duckdb

from cdp.database import DATABASE, attach
from cdp.funnel import funnel_groups
from cdp.guard import ANSWERED, create_log, has_log, read_log, save_to_log
from cdp.ingest import load_folder
from cdp.normalize import normalize
from cdp.privacy import build_private_tables
from cdp.profile import build_profile
from cdp.question import Question, matching_patients
from cdp.trust import Check, check_output

REPORTS = {"rule_report": "step", "rejected_rows": "file, line"}


class AnswerChanged(Exception):
    """Making the data private changed the answer, so the output cannot be trusted."""


def run_pipeline(data: Path, out: Path, question: Question, key: bytes) -> list[Check]:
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
        unfinished.replace(out / DATABASE)  # a failed run never replaces the last good database
        return check_output(con, data, out, question)
    finally:
        con.close()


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


def copy_log(con: duckdb.DuckDBPyConnection, previous: str) -> None:
    """Keep the memory when the pipeline runs again, or a new run would let someone repeat the attack.

    A new key changes every made-up ID, so the saved IDs are no use. Each earlier question is asked again on the new data.
    """
    revealed = {}
    for asked_at, asked_for, settings, decision in read_log(con, previous):
        question = Question.model_construct(**json.loads(settings))  # not checked again, see funnel_groups
        if decision == ANSWERED and (asked_for, settings) not in revealed:
            revealed[asked_for, settings] = groups_behind(con, asked_for, question)
        save_to_log(con, asked_at, asked_for, question, decision, revealed.get((asked_for, settings), []))


def groups_behind(con: duckdb.DuckDBPyConnection, asked_for: str, question: Question) -> list[set[str]]:
    if asked_for == "funnel":
        return funnel_groups(con, question)
    if asked_for == "profile":
        return build_profile(con, question)[1]
    return [matching_patients(con, question, schema="private")]
