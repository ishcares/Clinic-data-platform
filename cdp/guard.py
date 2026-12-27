"""Step 5: the only way to get an answer out. It gives a count, never a record, and never about a small group."""
from dataclasses import dataclass
from typing import Optional

import duckdb

from cdp.question import Question, matching_patients

SMALLEST_COUNT = 10


@dataclass
class Answer:
    count: Optional[int] = None
    refused: Optional[str] = None


def ask(con: duckdb.DuckDBPyConnection, question: Question) -> Answer:
    count = len(matching_patients(con, question, schema="private"))
    if count < SMALLEST_COUNT:
        # The message is the same for 0 and for 9, so a refusal does not give away the count.
        return Answer(refused=f"fewer than {SMALLEST_COUNT} patients match")
    return Answer(count=count)
