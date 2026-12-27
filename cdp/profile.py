"""A safe summary of the patients behind a question: counts in wide bands and one median, never a record."""
import csv
import statistics
from itertools import combinations
from pathlib import Path
from typing import Literal, NamedTuple, Optional, Union

import duckdb
from pydantic import BaseModel, model_validator

from cdp.database import open_database
from cdp.guard import SMALLEST_GROUP, check_and_log
from cdp.question import Question, lab_conditions, matching_patients, start_day

SUPPRESSED = "suppressed"
LAB_BANDS = Path(__file__).parent / "reference" / "lab_bands.csv"
BandCounts = dict[str, Union[int, Literal["suppressed"]]]
Bands = dict[str, set[str]]  # band name -> made-up IDs of the patients in it


class Band(NamedTuple):
    name: str
    lowest: float
    highest: float


AGE_BANDS = [Band("under 18", 0, 17), Band("18-39", 18, 39), Band("40-59", 40, 59), Band("60-79", 60, 79),
             Band("80+", 80, float("inf"))]


class ProfileQuestion(Question):
    """The same settings as a count."""

    @model_validator(mode="after")
    def check_there_is_a_start_day(self):
        if not (self.drug or self.diagnosis):
            raise ValueError("A profile is measured from the start day. Fill in a drug or a diagnosis too")
        return self


class Profile(BaseModel):
    patients: int
    age_on_start_day: BandCounts
    gender: BandCounts
    highest_lab_value: Optional[BandCounts] = None
    median_years_to_first_lab: Optional[float] = None


def ask_profile(out: Path, question: ProfileQuestion) -> Optional[Profile]:
    """None means refused."""
    with open_database(out, read_only=True) as con:
        profile, groups = build_profile(con, question)
    with open_database(out) as con:  # the auditor has to write to its log
        refused = check_and_log(con, "profile", question, groups)
    return None if refused else profile


def build_profile(con: duckdb.DuckDBPyConnection, question: Question) -> tuple[Optional[Profile], list[set[str]]]:
    """Returns the profile and every group of patients it would reveal, so the auditor can check them all."""
    patients = matching_patients(con, question, schema="private")
    if len(patients) < SMALLEST_GROUP:
        return None, [patients]
    facts = patient_facts(con, question, patients)

    ages = split(AGE_BANDS, {p: age for p, age, _, _, _ in facts}, question.min_age)
    genders = {gender: {p for p, _, g, _, _ in facts if g == gender} for gender in ("F", "M")}
    if unknown := patients - genders["F"] - genders["M"]:
        genders["not F or M"] = unknown
    profile = Profile(patients=len(patients), age_on_start_day=safe_counts(ages), gender=safe_counts(genders))
    sections = [ages, genders]

    if question.lab and question.lab_timing == "after":
        years = [days / 365.25 for _, _, _, _, days in facts]
        profile.median_years_to_first_lab = round(statistics.median(years), 1)
        if bands := lab_bands(question.lab):
            highest = split(bands, {p: value for p, _, _, value, _ in facts}, question.above, above=True)
            profile.highest_lab_value = safe_counts(highest)
            sections.append(highest)
    return profile, [patients] + [group for section in sections for group in revealed_groups(section)]


def patient_facts(con: duckdb.DuckDBPyConnection, question: Question, patients: set[str]) -> list[tuple]:
    """For each patient: ID, age on the start day, gender, highest matching lab value, days to the first matching lab."""
    labs = f"left join private.labs l on {lab_conditions(question)}" if question.lab else ""
    lab_facts = "max(l.value), date_diff('day', any_value(start.day), min(l.date))" if question.lab else "null, null"
    sql = f"""select p.patient_id, any_value(start.age), any_value(p.gender), {lab_facts}
              from private.patients p join ({start_day(question, 'private')}) start using (patient_id) {labs}
              where p.patient_id in (select unnest($patients::text[])) group by p.patient_id"""
    values = {**question.model_dump(), "patients": sorted(patients)}
    return con.execute(sql, {name: value for name, value in values.items() if f"${name}" in sql}).fetchall()


def lab_bands(lab: str) -> list[Band]:
    with LAB_BANDS.open(encoding="utf-8") as file:
        return [Band(row["band"], float(row["lowest"]), float(row["highest"])) for row in csv.DictReader(file)
                if row["code"] == lab]


def split(bands: list[Band], values: dict[str, float], limit: Optional[float], above: bool = False) -> Bands:
    """Bands that the question itself rules out are not shown, for example under 18 when min_age is 18."""
    if limit is not None:
        bands = [band for band in bands if (band.highest > limit if above else band.highest >= limit)]
    patients_in = {band.name: set() for band in bands}
    for patient, value in values.items():
        # A value between two bands, such as 6.45, goes to the lower one, so nobody is left out.
        fitting = [band for band in bands if band.lowest <= value] or bands[:1]
        patients_in[fitting[-1].name].add(patient)
    return patients_in


def bands_to_hide(bands: Bands) -> list[str]:
    """Hide bands of 1 to 9, then the next smallest until the hidden patients add up to at least 10.

    Hiding only the small bands is not enough: the total minus the visible bands would still show how many were hidden.
    """
    sizes = {name: len(patients) for name, patients in bands.items() if patients}
    smallest_first = sorted(sizes, key=sizes.get)
    hidden = [name for name in smallest_first if sizes[name] < SMALLEST_GROUP]
    visible = smallest_first[len(hidden):]
    while hidden and visible and sum(sizes[name] for name in hidden) < SMALLEST_GROUP:
        hidden.append(visible.pop(0))
    return hidden


def safe_counts(bands: Bands) -> BandCounts:
    hidden = bands_to_hide(bands)
    return {name: SUPPRESSED if name in hidden else len(patients) for name, patients in bands.items()}


def revealed_groups(bands: Bands) -> list[set[str]]:
    """Anyone can add visible bands together, or subtract them from the total. So every combination is revealed."""
    hidden = bands_to_hide(bands)
    parts = [patients for name, patients in bands.items() if patients and name not in hidden]
    if hidden:
        parts.append(set().union(*(bands[name] for name in hidden)))
    return [set().union(*chosen) for size in range(1, len(parts)) for chosen in combinations(parts, size)]
