"""Readable names for common codes. The list is the same for any data, so a name never shows that a patient exists."""
import csv
from pathlib import Path

CODE_NAMES = Path(__file__).parent / "reference" / "code_names.csv"


def load_names() -> dict[str, dict[str, str]]:
    names = {"diagnosis": {}, "lab": {}}
    with CODE_NAMES.open(encoding="utf-8") as file:
        for row in csv.DictReader(file):
            names[row["field"]][row["code"]] = row["name"]
    return names


def with_name(field: str, code: str) -> str:
    name = load_names()[field].get(code)
    return f"{name} ({code})" if name else f"{field} {code}"
