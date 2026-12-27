"""Turn a prescription description into its generic drug name.

"24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet" -> "metformin"
"""
import csv
import re
from pathlib import Path

PREFIX = re.compile(r"^(nda\d+ )?(abuse-deterrent )?(\d[\d.]* ?(ml|hr|actuat) )?")
BRAND_IN_BRACKETS = re.compile(r"\[.*?\]")
SALTS = {
    "hydrochloride", "hydrocholoride", "hydrobromide", "bromide", "sulfate", "sodium", "potassium", "acetate",
    "propionate", "maleate", "succinate", "bitartrate", "monohydrate", "modified", "macrocrystals",
}
# Here the salt is the drug itself, so "ferrous sulfate" must not become "ferrous".
MINERALS = {"ferrous", "sodium", "potassium", "calcium", "magnesium"}


def load_special_names() -> dict[str, str]:
    path = Path(__file__).parent / "reference" / "drug_names.csv"
    with open(path, newline="", encoding="utf-8") as file:
        return {row["name_in_file"]: row["generic_name"] for row in csv.DictReader(file)}


SPECIAL_NAMES = load_special_names()


def generic_name(description: str) -> str:
    text = " ".join(BRAND_IN_BRACKETS.sub("", description.lower()).split())
    text = PREFIX.sub("", text)
    return " / ".join(clean_ingredient(part) for part in text.split(" / "))


def clean_ingredient(text: str) -> str:
    words = re.split(r" \d", text)[0].split()  # the name ends where the strength starts
    while len(words) > 1 and words[-1] in SALTS and words[-2] not in MINERALS:
        words.pop()
    name = " ".join(words)
    return SPECIAL_NAMES.get(name, name)
