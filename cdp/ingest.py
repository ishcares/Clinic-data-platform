"""Step 1: load the four CSV files as plain text and log every line that cannot be read."""
import csv
from pathlib import Path

import duckdb

from cdp.rules import add_to_report

REQUIRED_COLUMNS = {
    "patients": ["Id", "BIRTHDATE", "DEATHDATE", "SSN", "DRIVERS", "PASSPORT", "FIRST", "LAST",
                 "MAIDEN", "RACE", "ETHNICITY", "GENDER", "ADDRESS"],
    "conditions": ["START", "STOP", "PATIENT", "CODE", "DESCRIPTION"],
    "medications": ["START", "STOP", "PATIENT", "CODE", "DESCRIPTION"],
    "observations": ["DATE", "PATIENT", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
}


class BadFolder(Exception):
    """The data folder does not have the expected files or columns."""


def load_folder(con: duckdb.DuckDBPyConnection, folder: Path) -> None:
    check_folder(folder)
    con.execute("create schema raw")
    # Only the place of a rejected row is stored, never its content: the log is an output too.
    con.execute("create table rejected_rows (file text, line bigint, rule text, reason text)")
    con.execute("create table rule_report (step integer, file text, rule text, action text, rows bigint)")
    for name in REQUIRED_COLUMNS:
        load_file(con, name, folder / f"{name}.csv")
        rows = con.execute(f"select count(*) from raw.{name}").fetchone()[0]
        add_to_report(con, name, "readable rows", "loaded", rows)


def check_folder(folder: Path) -> None:
    for name, columns in REQUIRED_COLUMNS.items():
        path = folder / f"{name}.csv"
        if not path.is_file():
            raise BadFolder(f"{path} is missing")
        header = read_header(path)
        missing = [column for column in columns if column not in header]
        if missing:
            raise BadFolder(f"{path.name} is missing columns: {', '.join(missing)}")


def read_header(path: Path) -> list[str]:
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as file:
        return next(csv.reader(file), [])


def load_file(con: duckdb.DuckDBPyConnection, name: str, path: Path) -> None:
    con.execute("drop table if exists reject_errors")
    con.execute("drop table if exists reject_scans")
    # Every column is text, so values stay as written. Guessing the format is off because one bad quote breaks it.
    # store_rejects collects unreadable lines instead of stopping.
    con.execute(
        f"""create table raw.{name} as
            select row_number() over () as line, nullif(trim(columns(*)), '')
            from read_csv(?, columns=?, header=true, auto_detect=false, delim=',', quote='"', escape='"',
                          store_rejects=true)""",
        [str(path), {column: "VARCHAR" for column in read_header(path)}],
    )
    line_count, blank_lines = scan_lines(path)
    con.execute(
        """create or replace temp table unreadable as
           select distinct line, 'broken line' as rule, 'wrong number of columns, bad quotes or bad characters' as reason
           from reject_errors
           union all select unnest(?::bigint[]), 'blank line', 'the line is empty'""",
        [blank_lines],
    )
    check_no_line_was_lost(con, name, path, line_count)
    use_real_line_numbers(con, name)
    con.execute("insert into rejected_rows select ?, line, rule, reason from unreadable", [path.name])
    removed = con.execute("select count(*) from unreadable").fetchone()[0]
    add_to_report(con, name, "unreadable line", "removed", removed)


def scan_lines(path: Path) -> tuple[int, list[int]]:
    """Count the lines without parsing them, and find the empty ones, which the CSV reader skips without telling us."""
    line_count, blank_lines = 0, []
    with open(path, "rb") as file:
        for line_count, line in enumerate(file, start=1):
            if not line.strip():
                blank_lines.append(line_count)
    return line_count, blank_lines


def check_no_line_was_lost(con: duckdb.DuckDBPyConnection, name: str, path: Path, line_count: int) -> None:
    """A quote that is never closed swallows the rows after it, so stop instead of giving a wrong answer."""
    loaded, unreadable, last = con.execute(
        f"select (select count(*) from raw.{name}), count(*), max(line) from unreadable").fetchone()
    lost = line_count - 1 - loaded - unreadable
    if lost:
        place = f" after line {last}" if last else ""
        raise BadFolder(f"{path.name}: {lost} lines were lost{place}. Look for a quote that is not closed on its own line")


def use_real_line_numbers(con: duckdb.DuckDBPyConnection, name: str) -> None:
    """Turn "nth readable row" into the line in the file: add the header and any unreadable lines above it."""
    con.execute(
        f"""update raw.{name} t set line = t.line + 1 + (
                select count(*)
                from (select line - 1 - row_number() over (order by line) as readable_rows_above from unreadable)
                where t.line > readable_rows_above)"""
    )
