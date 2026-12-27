"""Searches every output for the real values in patients.csv."""
import csv
import re
from pathlib import Path

from cdp.database import open_database

# Left out: titles and marital status ("M", "Mr."), which are normal words, and what the private data keeps on purpose
# (gender, race and ethnicity, plus dates, which have their own test).
IDENTIFYING = ["Id", "SSN", "DRIVERS", "PASSPORT", "FIRST", "LAST", "MAIDEN", "BIRTHPLACE", "ADDRESS", "CITY", "STATE",
               "COUNTY", "ZIP", "LAT", "LON"]


def find_real_details(folder: Path, out: Path) -> dict[str, int]:
    """How many real values were found, per column. The values are not returned, so a failed test cannot print them."""
    text = "\n".join(plain_words(value) for value in output_text(out))  # a match never runs from one value into the next
    with open(folder / "patients.csv", newline="", encoding="utf-8-sig", errors="replace") as file:
        patients = list(csv.DictReader(file))
    found = {}
    for column in IDENTIFYING:
        values = {plain_words(row[column] or "") for row in patients} - {"  "}
        count = sum(value in text for value in values)
        if count:
            found[column] = count
    return found


def output_text(out: Path) -> list[str]:
    texts = [line for path in out.glob("*.csv") for line in path.read_text(encoding="utf-8").splitlines()]
    with open_database(out) as con:
        columns = con.execute("""select table_name, column_name from duckdb_columns()
                                 where database_name = 'private' and data_type like 'VARCHAR%'""").fetchall()
        for table, column in columns:
            texts += [str(row[0]) for row in con.execute(f'select distinct "{column}" from private."{table}"').fetchall()]
    return texts


def plain_words(text: str) -> str:
    """ "999-12-3456" -> " 999 12 3456 ", so whole words are compared and "Ann" is not found in "annual"."""
    return f" {re.sub(r'[^0-9a-z]+', ' ', text.lower()).strip()} "
