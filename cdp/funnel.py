"""Where do patients drop off? Rounded counts, one step per rule, so researchers can adjust a study before the final count."""
from pathlib import Path
from typing import Optional

import duckdb
from pydantic import BaseModel

from cdp.database import open_database
from cdp.guard import SMALLEST_GROUP, check_and_log, rounded
from cdp.names import with_name
from cdp.question import Question, matching_patients

HIDDEN = f"fewer than {SMALLEST_GROUP}, hidden to protect privacy"
NOT_SHARED = "This answer can't be shared safely. Try a broader question."


class Step(BaseModel):
    rule: str
    patients: str
    about: Optional[int] = None  # the rounded number, for drawing bars. None when hidden
    drop: Optional[str] = None  # None for the first step
    biggest_drop: bool = False


def ask_funnel(out: Path, question: Question) -> Optional[list[Step]]:
    """None means refused."""
    rules = split_into_rules(question)
    with open_database(out, read_only=True) as con:
        groups = funnel_groups(con, question)
    with open_database(out) as con:  # the auditor has to write to its log
        refused = check_and_log(con, "funnel", question, groups)
    return None if refused else build_steps([label for label, _ in rules], [len(group) for group in groups])


def split_into_rules(question: Question) -> list[tuple[str, dict]]:
    """A label for each rule, and the settings that belong to it, in the order they apply."""
    rules = []
    if question.diagnosis:
        rules.append((with_name("diagnosis", question.diagnosis), {"diagnosis": question.diagnosis}))
    if question.drug:
        rules.append((f"took {question.drug}", {"drug": question.drug}))
    if question.min_age is not None:
        rules.append((f"aged {question.min_age}+ at start", {"min_age": question.min_age}))
    if question.lab:
        limits = [f"{word} {value:g}" for word, value in (("above", question.above), ("below", question.below)) if value is not None]
        timing = [] if question.lab_timing == "any" else [f"{question.lab_timing} the start day"]
        # One single test must meet the limits and the timing, so together they are one rule.
        rules.append((" ".join([with_name("lab", question.lab), *limits, *timing]),
                      question.model_dump(include={"lab", "above", "below", "lab_timing"})))
    return rules


def funnel_groups(con: duckdb.DuckDBPyConnection, question: Question) -> list[set[str]]:
    """The patients left after each rule."""
    settings, groups = {}, []
    for _, rule in split_into_rules(question):
        settings |= rule
        # Not checked again: a question from an old log must still work if the checks get stricter.
        groups.append(matching_patients(con, Question.model_construct(**settings), schema="private"))
    return groups


def build_steps(labels: list[str], sizes: list[int]) -> list[Step]:
    steps, drops = [], []
    for n, (label, size) in enumerate(zip(labels, sizes)):
        about = rounded(size)
        step = Step(rule=label if n == 0 else f"+ {label}", about=about, patients=HIDDEN if about is None else f"about {about}")
        drop = 0
        if n > 0:
            step.drop, drop = describe_drop(sizes[n - 1], size)
        steps.append(step)
        drops.append(drop)
    if max(drops) > 0:
        steps[drops.index(max(drops))].biggest_drop = True
    return steps


def describe_drop(before: int, after: int) -> tuple[str, int]:
    """The words to show, and the visible size of the drop (0 when it is hidden).

    The drop is worked out from the rounded counts that are already visible. Rounding the real drop separately would be
    an extra clue to the real counts.
    """
    if rounded(before) is None:
        return "hidden to protect privacy", 0
    if rounded(after) is None:
        return "hidden to protect privacy", rounded(before)
    if before == after:
        return "no change", 0
    if before - after < SMALLEST_GROUP:
        return HIDDEN, 0
    drop = rounded(before) - rounded(after)
    return f"about {drop}", drop
