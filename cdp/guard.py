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
RESET = "reset"


@dataclass
class Answer:
    count: Optional[int] = None
    refused: bool = False


def ask(con: duckdb.DuckDBPyConnection, question: Question) -> Answer:
    patients = matching_patients(con, question, schema="private")
    refused = check_and_log(con, "count", question, [patients])
    return Answer(refused=True) if refused else Answer(count=len(patients))


def check_and_log(con: duckdb.DuckDBPyConnection, asked_for: str, question: Question, groups: list[set[str]]) -> bool:
    """groups: every group of patients that the answer would reveal. True means refused."""
    reason = reason_to_refuse(con, groups, is_rounded=asked_for == "funnel")
    save_to_log(con, datetime.now(), asked_for, question, reason or ANSWERED, groups)
    return reason is not None


def reason_to_refuse(con: duckdb.DuckDBPyConnection, groups: list[set[str]], is_rounded: bool) -> Optional[str]:
    if not is_rounded and any(len(patients) < SMALLEST_GROUP for patients in groups):
        return TOO_FEW  # a funnel hides its small steps instead
    earlier_groups = earlier_answers(con)
    for patients in groups:
        if (patients, False) in earlier_groups or (patients, is_rounded) in earlier_groups:
            continue  # already revealed at least this exactly, so saying it again gives away nothing new
        for earlier, earlier_is_rounded in earlier_groups:
            # Compare the patients, not the counts: unrelated groups can have almost the same size.
            if 0 < len(patients ^ earlier) < SMALLEST_GROUP:
                # Two rounded answers that show the same number do not reveal the difference between them.
                if not (is_rounded and earlier_is_rounded and rounded(len(patients)) == rounded(len(earlier))):
                    return TOO_CLOSE
    return None


def rounded(count: int) -> Optional[int]:
    """To the nearest 10, with 5 rounded up. None means too small to show."""
    return None if count < SMALLEST_GROUP else (count + 5) // 10 * 10


def create_log(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""create table private.query_log
                   (asked_at timestamp, asked_for text, question text, decision text, revealed text[][])""")


def has_log(con: duckdb.DuckDBPyConnection, database: str, column: str = "asked_at") -> bool:
    return con.execute("""select 1 from duckdb_columns()
                          where database_name = ? and table_name = 'query_log' and column_name = ?""",
                       [database, column]).fetchone() is not None


def read_log(con: duckdb.DuckDBPyConnection, database: str = "private") -> list[tuple]:
    """For the data owner. The real count is left out, because the owner may show this list to someone."""
    asked_for = "asked_for" if has_log(con, database, column="asked_for") else "'count'"  # logs from before profiles
    return con.execute(f"""select asked_at, {asked_for}, question, decision from {database}.query_log
                           order by rowid""").fetchall()


def earlier_answers(con: duckdb.DuckDBPyConnection) -> list[tuple[set[str], bool]]:
    """Each group revealed since the last reset, and whether only its rounded count was shown."""
    rows = con.execute("""select distinct unnest(revealed), asked_for = 'funnel' from private.query_log
                          where decision = ? and rowid > coalesce(
                              (select max(rowid) from private.query_log where asked_for = ?), -1)""",
                       [ANSWERED, RESET]).fetchall()
    return [(set(patients), is_rounded) for patients, is_rounded in rows]


def forget_earlier_answers(con: duckdb.DuckDBPyConnection) -> None:
    """For demos only. The old entries stay in the log, so a reset cannot hide what was asked before it."""
    save_to_log(con, datetime.now(), RESET, Question.model_construct(), "memory cleared", [])


def save_to_log(con: duckdb.DuckDBPyConnection, asked_at: datetime, asked_for: str, question: Question, decision: str,
                groups: list[set[str]]) -> None:
    revealed = [sorted(patients) for patients in groups] if decision == ANSWERED else []
    con.execute("insert into private.query_log values (?, ?, ?, ?, ?::text[][])",
                [asked_at, asked_for, question.model_dump_json(exclude_none=True), decision, revealed])
