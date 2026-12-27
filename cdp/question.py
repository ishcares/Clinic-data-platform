"""Step 3: a research question is data, not code. Change the settings file to ask something new."""
import tomllib
from pathlib import Path
from typing import Literal, Optional

import duckdb
from pydantic import BaseModel, ConfigDict, Field, model_validator


OLDEST_AGE = 90  # the private data shows every age from 90 up as 90, which means "90 or over"
DEFAULT_QUESTION = Path(__file__).parent.parent / "questions" / "metformin_hba1c.toml"


class Question(BaseModel):
    """A patient counts only if every setting that is filled in is true for them."""

    model_config = ConfigDict(extra="forbid")  # a misspelt setting must fail, not be ignored

    text: str = ""
    diagnosis: Optional[str] = Field(None, min_length=1)  # SNOMED code, from any date
    drug: Optional[str] = Field(None, min_length=3)  # generic name, or part of it
    lab: Optional[str] = Field(None, min_length=1)  # LOINC code
    above: Optional[float] = None
    below: Optional[float] = None
    lab_timing: Literal["any", "before", "after"] = "any"  # compared with the start day
    min_age: Optional[int] = None  # on the start day

    @model_validator(mode="after")
    def check_settings_fit_together(self):
        if not (self.diagnosis or self.drug or self.lab):
            raise ValueError("Fill in at least a diagnosis, a drug or a lab test")
        if not self.lab and (self.above is not None or self.below is not None or self.lab_timing != "any"):
            raise ValueError("A lab value or a test day needs a lab test. Fill in the lab test too")
        if self.above is not None and self.below is not None and self.above >= self.below:
            raise ValueError("'Above' must be smaller than 'below'")
        if self.min_age is not None and self.min_age > OLDEST_AGE:
            raise ValueError(f"Ages {OLDEST_AGE} and over are grouped to protect privacy, so ask for {OLDEST_AGE} or less")
        if (self.lab_timing != "any" or self.min_age is not None) and not (self.drug or self.diagnosis):
            raise ValueError("An age or a test day is measured from the start day. Fill in a drug or a diagnosis too")
        return self


def load_question(path: Path) -> Question:
    return Question(**tomllib.loads(path.read_text(encoding="utf-8")))


def matching_patients(con: duckdb.DuckDBPyConnection, question: Question, schema: str) -> set[str]:
    joins, conditions = [], ["true"]
    if question.drug or question.diagnosis:
        joins.append(f"join ({start_day(question, schema)}) start using (patient_id)")
    if question.diagnosis:
        conditions.append(f"patient_id in (select patient_id from {schema}.diagnoses where code = $diagnosis)")
    if question.min_age is not None:
        conditions.append("start.age >= $min_age")
    if question.lab:
        conditions.append(f"exists (select 1 from {schema}.labs l where {lab_conditions(question)})")

    sql = f"select patient_id from {schema}.patients p {' '.join(joins)} where {' and '.join(conditions)}"
    values = question.model_dump(exclude_none=True, exclude={"text", "lab_timing"})
    return {row[0] for row in con.execute(sql, values).fetchall()}


def start_day(question: Question, schema: str) -> str:
    """The start day is the first day of the drug or, if no drug is given, of the diagnosis."""
    table, match = ("drugs", "contains(drug, lower($drug))") if question.drug else ("diagnoses", "code = $diagnosis")
    return f"""select patient_id, min(start_date) as day, min(age_at_start) as age
               from {schema}.{table} where {match} group by patient_id"""


def lab_conditions(question: Question) -> str:
    """One single test must meet all of these, not one test for the value and another for the day."""
    conditions = ["l.patient_id = p.patient_id", "l.code = $lab"]
    if question.above is not None:
        conditions.append("l.value > $above")
    if question.below is not None:
        conditions.append("l.value < $below")
    if question.lab_timing == "after":
        conditions.append("l.date > start.day")
    if question.lab_timing == "before":
        conditions.append("l.date < start.day")
    return " and ".join(conditions)
