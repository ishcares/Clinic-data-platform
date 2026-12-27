"""Step 5: the only way to get an answer out. It gives a count, never a record, and never about a small group."""
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import duckdb

from cdp.question import Question, matching_patients

SMALLEST_GROUP = 10
# These reasons are only for the private log. The person asking sees a plain refusal, because a reason is a clue.
TOO_FEW = f"fewer than {SMALLEST_GROUP} patients match"
TOO_CLOSE = f"with an earlier answer, it would reveal a group of fewer than {SMALLEST_GROUP} patients"
ANSWERED = "answered"


@dataclass
class Answer:
    count: Optional[int] = None
    refused: bool = False


def ask(con: duckdb.DuckDBPyConnection, question: Question) -> Answer:
    patients = matching_patients(con, question, schema="private")
    reason = reason_to_refuse(con, patients)
    save_to_log(con, datetime.now(), question, reason or ANSWERED, patients)
    return Answer(refused=True) if reason else Answer(count=len(patients))


def reason_to_refuse(con: duckdb.DuckDBPyConnection, patients: set[str]) -> Optional[str]:
    if len(patients) < SMALLEST_GROUP:
        return TOO_FEW
    for earlier in earlier_answers(con):
        # Compare the patients, not the counts: unrelated groups can have almost the same size.
        in_only_one_group = patients ^ earlier
        if 0 < len(in_only_one_group) < SMALLEST_GROUP:
            return TOO_CLOSE
    return None


def create_log(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("create table private.query_log (asked_at timestamp, question text, decision text, patients text[])")


def earlier_answers(con: duckdb.DuckDBPyConnection) -> list[set[str]]:
    rows = con.execute("select distinct patients from private.query_log where decision = ?", [ANSWERED]).fetchall()
    return [set(patients) for (patients,) in rows]


def has_log(con: duckdb.DuckDBPyConnection, database: str) -> bool:
    return con.execute("select 1 from duckdb_tables() where database_name = ? and table_name = 'query_log'",
                       [database]).fetchone() is not None


def read_log(con: duckdb.DuckDBPyConnection, database: str = "private") -> list[tuple]:
    """For the data owner. The real count is left out, because the owner may show this list to someone."""
    return con.execute(f"select asked_at, decision, question from {database}.query_log order by asked_at").fetchall()


def copy_log(con: duckdb.DuckDBPyConnection, previous: str) -> None:
    """Keep the memory when the pipeline runs again, or a new run would let someone repeat the attack.

    A new key changes every made-up ID, so the saved IDs are no use. Each earlier question is asked again on the new data.
    """
    groups = {}
    for asked_at, decision, settings in read_log(con, previous):
        question = Question.model_validate_json(settings)
        if decision == ANSWERED and settings not in groups:
            groups[settings] = matching_patients(con, question, schema="private")
        save_to_log(con, asked_at, question, decision, groups.get(settings, set()))


def save_to_log(con: duckdb.DuckDBPyConnection, asked_at: datetime, question: Question, decision: str,
                patients: set[str]) -> None:
    con.execute("insert into private.query_log values (?, ?, ?, ?::text[])",
                [asked_at, question.model_dump_json(exclude_none=True), decision, sorted(patients)])
