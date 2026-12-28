"""Step 6: check the finished output. Every line of the trust report is tested on each run, never just claimed."""
import csv
import re
import secrets
from pathlib import Path
from typing import NamedTuple, Optional

import duckdb

from cdp.database import DATABASE, attach
from cdp.guard import SMALLEST_GROUP, ask, create_log
from cdp.privacy import build_private_tables
from cdp.question import OLDEST_AGE, Question, matching_patients

RESEARCH_ANSWER = "Research answer"
PRIVATE_TABLES = {"patients": "patients", "conditions": "diagnoses", "medications": "drugs", "observations": "labs"}


class Check(NamedTuple):
    name: str
    passed: Optional[bool]  # None: this data has nothing to test it with
    detail: str


def check_output(con: duckdb.DuckDBPyConnection, data: Path, out: Path, question: Question) -> list[Check]:
    """Needs the connection that made the output, because the real dates and IDs exist only in its memory."""
    patients = real_ids(con, matching_patients(con, question, schema="clean"))
    attach(con, out / DATABASE, read_only=True)
    checks = [check_leaks(con, data, out), check_dates(con), check_oldest(con), check_rejected_rows(con)]
    con.execute("detach private")

    # A second private copy, in memory only, with a new key. The tests below never reach the real question log.
    attach(con, Path(":memory:"))
    build_private_tables(con, secrets.token_hex(32).encode())
    create_log(con)
    same = real_ids(con, matching_patients(con, question, schema="private"), "fake_id") == patients
    checks.insert(0, Check(RESEARCH_ANSWER, same, "same patients with a second secret key" if same else
                           "a second secret key gives different patients"))
    checks += [check_attack(con, question), check_small_group(con)]
    con.execute("detach private")
    return checks


def real_ids(con, patients: set[str], column: str = "real_id") -> set[str]:
    return {row[0] for row in con.execute(f"select real_id from id_map where {column} in (select unnest(?::text[]))",
                                          [sorted(patients)]).fetchall()}


def check_leaks(con, data: Path, out: Path) -> Check:
    """Look for real ID numbers, addresses and full names. A surname alone can be an ordinary word, such as "White"."""
    texts = {plain_words(value) for value in output_text(con, out)}
    words = {word for text in texts for word in text.split()}
    everything = "\n".join(texts)
    with open(data / "patients.csv", newline="", encoding="utf-8-sig", errors="replace") as file:
        patients = list(csv.DictReader(file))
    values = {plain_words(row[column] or "") for row in patients
              for column in ["Id", "SSN", "DRIVERS", "PASSPORT", "ADDRESS"]} - {"  "}
    # Most values contain a word that is in no output, so the slow search runs only for the few that are left.
    found = sum(words.issuperset(value.split()) and value in everything for value in values)

    names = {(plain_words(row["FIRST"] or ""), plain_words(row[surname] or "")) for row in patients
             for surname in ["LAST", "MAIDEN"]}
    names = {(first, last) for first, last in names if first.strip() and last.strip()}
    possible = [name for name in names if words.issuperset("".join(name).split())]
    found += sum(any(first in text and last in text for text in texts) for first, last in possible)
    return Check("Leak scan", found == 0, f"{found:,} of {len(values) + len(names):,} real names, ID numbers and "
                                          "addresses found in the output")


def output_text(con, out: Path) -> list[str]:
    """Every text value in the private database and the reports. Numbers in the reports are only lines and counts."""
    texts = []
    for path in out.glob("*.csv"):
        with open(path, newline="", encoding="utf-8") as file:
            texts += [cell for row in csv.reader(file) for cell in row if not cell.isdigit()]
    for table, column in private_columns(con, "VARCHAR%"):
        texts += [str(row[0]) for row in con.execute(f'select distinct "{column}" from private."{table}"').fetchall()]
    return texts


def plain_words(text: str) -> str:
    """ "999-12-3456" -> " 999 12 3456 ", so whole words are compared and "Ann" is not found in "annual"."""
    return f" {re.sub(r'[^0-9a-z]+', ' ', text.lower()).strip()} "


def private_columns(con, data_type: str) -> list[tuple[str, str]]:
    return con.execute("""select table_name, column_name from duckdb_columns()
                          where database_name = 'private' and data_type like ?""", [data_type]).fetchall()


def check_dates(con) -> Check:
    shifted = wrong = missing = 0
    for table, column in private_columns(con, "DATE"):
        saved, real = con.execute(f"select count(p.{column}), (select count({column}) from clean.{table}) "
                                  f"from private.{table} p").fetchone()
        shifted, missing = shifted + saved, missing + real - saved
        wrong += con.execute(f"""select count(*) from (
            select fake_id, {column} + days from private.{table} join id_map on fake_id = patient_id where {column} is not null
            except all select fake_id, {column} from clean.{table} join id_map on real_id = patient_id)""").fetchone()[0]
    least, most = con.execute("select min(days), max(days) from id_map").fetchone()
    passed = wrong == 0 and least >= 1 and missing == rows_changed(con, "birth date hidden%")
    result = "every one moves back to the real date" if passed else f"{wrong:,} are wrong or some dates are missing"
    return Check("Dates", passed, f"{shifted:,} shifted by {least} to {most} days, and {result}")


def check_oldest(con) -> Check:
    too_old = con.execute(f"""select
        (select count(*) from private.diagnoses where age_at_start > {OLDEST_AGE})
        + (select count(*) from private.drugs where age_at_start > {OLDEST_AGE})
        + (select count(*) from private.patients
           where birth_date + interval {OLDEST_AGE} year <= coalesce(death_date, current_date))""").fetchone()[0]
    grouped, hidden = rows_changed(con, "age % grouped as %"), rows_changed(con, "birth date hidden%")
    return Check(f"Ages {OLDEST_AGE} and over", too_old == 0,
                 f"{grouped:,} grouped as {OLDEST_AGE}+, {hidden:,} birth dates left out, {too_old:,} still visible")


def rows_changed(con, rule: str) -> int:
    return con.execute("select coalesce(sum(rows), 0) from private.rule_report where rule like ?", [rule]).fetchone()[0]


def check_rejected_rows(con) -> Check:
    """Every row of every file must be either in the private data or in the log."""
    lost = 0
    for name, table in PRIVATE_TABLES.items():
        lost += con.execute(f"""select abs(
            (select sum(rows) from private.rule_report where file = $file and rule in ('readable rows', 'unreadable line'))
            - (select count(*) from private.{table})
            - (select count(*) from private.rejected_rows where file = $file))""", {"file": f"{name}.csv"}).fetchone()[0]
    logged, no_reason = con.execute("""select count(*), count(*) filter (where coalesce(reason, '') = '')
                                       from private.rejected_rows""").fetchone()
    return Check("Rejected rows", lost == 0 and no_reason == 0,
                 f"{logged:,} logged with a reason, {lost + no_reason:,} dropped silently")


def check_attack(con, question: Question) -> Check:
    """Ask the research question, then again with a higher age that would single out 1 to 9 patients."""
    name = "Two-question attack"
    nothing_to_test = Check(name, None, "no second question in this data would reveal a small group")
    patients = matching_patients(con, question, schema="private")
    if len(patients) < SMALLEST_GROUP or not (question.drug or question.diagnosis):
        return nothing_to_test
    for age in range((question.min_age or 0) + 1, OLDEST_AGE + 1):
        second = question.model_copy(update={"min_age": age})
        others = matching_patients(con, second, schema="private")
        if len(others) < SMALLEST_GROUP:
            break
        if 0 < len(patients - others) < SMALLEST_GROUP:
            stopped = not ask(con, question).refused and ask(con, second).refused
            return Check(name, stopped, f"the same question with age {age}+ was {'refused' if stopped else 'NOT refused'}")
    return nothing_to_test


def check_small_group(con) -> Check:
    name = f"Counts under {SMALLEST_GROUP}"
    rare = con.execute(f"""select code from private.diagnoses group by code
                           having count(distinct patient_id) < {SMALLEST_GROUP} order by code limit 1""").fetchone()
    if not rare:
        return Check(name, None, "no diagnosis in this data is that rare")
    refused = ask(con, Question(diagnosis=rare[0])).refused
    return Check(name, refused, f"a question about a rare diagnosis was {'refused' if refused else 'NOT refused'}")
