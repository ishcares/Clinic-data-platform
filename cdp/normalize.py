"""Step 2: clean the raw rows, one rule at a time."""
import duckdb

from cdp.drugs import generic_name
from cdp.labs import use_one_unit_per_lab
from cdp.rules import add_to_report, change, reject

RECORD_FILES = ["conditions", "medications", "observations"]
START_COLUMN = {"patients": "BIRTHDATE", "conditions": "START", "medications": "START", "observations": "DATE"}
REQUIRED_VALUES = {
    "patients": ["Id", "BIRTHDATE"],
    "conditions": ["PATIENT", "START", "CODE"],
    "medications": ["PATIENT", "START", "DESCRIPTION"],
    "observations": ["PATIENT", "DATE", "CODE", "VALUE"],
}
# Every text column that is copied into the private data.
COPIED_TEXT = {
    "conditions": ["CODE", "DESCRIPTION"],
    "medications": ["CODE", "DESCRIPTION"],
    "observations": ["CODE", "DESCRIPTION", "UNITS"],
}
TIMESTAMP = r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}"
DATE = r"^\d{4}-\d{2}-\d{2}$"


def normalize(con: duckdb.DuckDBPyConnection) -> None:
    for name in START_COLUMN:
        reject_repeated_rows(con, name)  # before dates are cut, or same-day retests would look repeated
        reject_blank_required(con, name)
        clean_start_date(con, name)
    reject_repeated_patients(con)
    clean_stop_date(con, "patients", "DEATHDATE")
    clean_stop_date(con, "conditions", "STOP")
    clean_stop_date(con, "medications", "STOP")
    for name in RECORD_FILES:
        reject_unknown_patients(con, name)
        reject_before_birth(con, name)
        reject_identifying_text(con, name)
    use_generic_drug_names(con)
    keep_blanks(con, "observations", "UNITS")
    use_one_unit_per_lab(con)
    build_clean_tables(con)


def reject_repeated_rows(con, name: str) -> None:
    columns = [row[0] for row in con.execute(f"describe raw.{name}").fetchall() if row[0] != "line"]
    same_row = ", ".join(f'"{column}"' for column in columns)
    reject(con, name, "repeated row", "exact copy of an earlier row",
           f"line in (select line from raw.{name} qualify row_number() over (partition by {same_row} order by line) > 1)")


def reject_blank_required(con, name: str) -> None:
    columns = REQUIRED_VALUES[name]
    reject(con, name, "blank required value", f"one of these is blank: {', '.join(columns)}",
           " or ".join(f"{column} is null" for column in columns))


def clean_start_date(con, name: str) -> None:
    start = START_COLUMN[name]
    # Cut the text instead of converting it: a time zone change could move the row to another day.
    change(con, name, f"{start} timestamp cut to date", f"{start} = left({start}, 10)", f"regexp_matches({start}, '{TIMESTAMP}')")
    reject(con, name, "impossible date", f"{start} is not a real YYYY-MM-DD date between 1900 and today",
           f"not {is_real_date(start)}")


def clean_stop_date(con, name: str, stop: str) -> None:
    """A bad stop date does not spoil the start date, so keep the row and say what is known about the stop."""
    change(con, name, f"{stop} timestamp cut to date", f"{stop} = left({stop}, 10)", f"regexp_matches({stop}, '{TIMESTAMP}')")
    is_bad = f"{stop} is not null and (not {is_real_date(stop)} or {stop} < {START_COLUMN[name]})"
    keep_blanks(con, name, stop)
    con.execute(f"alter table raw.{name} add column stop_status text")
    con.execute(f"""update raw.{name} set stop_status = case when {stop} is null then 'no stop date'
                    when {is_bad} then 'bad stop date' else 'stopped' end""")
    change(con, name, f"bad {stop} blanked", f"{stop} = null", is_bad)


def keep_blanks(con, name: str, column: str) -> None:
    """These blanks are normal, so they stay blank: guessing a value would invent medical facts."""
    rows = con.execute(f"select count(*) from raw.{name} where {column} is null").fetchone()[0]
    add_to_report(con, name, f"blank {column} left blank", "kept", rows)


def is_real_date(column: str) -> str:
    # The pattern is checked too, because the database would also accept shapes like 2020-1-5.
    return (f"(regexp_matches({column}, '{DATE}') and "
            f"coalesce(try_cast({column} as date) between date '1900-01-01' and current_date, false))")


def reject_repeated_patients(con) -> None:
    reject(con, "patients", "repeated patient ID", "this Id already appeared on an earlier line",
           "line in (select line from raw.patients qualify row_number() over (partition by Id order by line) > 1)")


def reject_unknown_patients(con, name: str) -> None:
    reject(con, name, "unknown patient", "PATIENT is not in the cleaned patients file",
           "PATIENT not in (select Id from raw.patients)")


def reject_before_birth(con, name: str) -> None:
    start = START_COLUMN[name]
    reject(con, name, "before birth", f"{start} is earlier than the patient's birth date",
           f"line in (select r.line from raw.{name} r join raw.patients p on p.Id = r.PATIENT where r.{start} < p.BIRTHDATE)")


def reject_identifying_text(con, name: str) -> None:
    """These columns reach the private data, so a row that names its own patient must not."""
    text = f"lower(concat_ws(' | ', {', '.join(f'r.{column}' for column in COPIED_TEXT[name])}))"
    numbers = " or ".join(f"contains({text}, lower(p.{column}))" for column in ["Id", "SSN", "DRIVERS", "PASSPORT", "ADDRESS"])
    # First name and surname together, because one alone can be an ordinary word: "White" is in "White oak IgE".
    surname = f"(contains({text}, lower(p.LAST)) or contains({text}, lower(p.MAIDEN)))"
    full_name = f"(contains({text}, lower(p.FIRST)) and {surname})"
    reject(con, name, "identifying text", "the row contains the patient's own name, address or ID number",
           f"line in (select r.line from raw.{name} r join raw.patients p on p.Id = r.PATIENT where {numbers} or {full_name})")


def use_generic_drug_names(con) -> None:
    names = [row[0] for row in con.execute("select distinct DESCRIPTION from raw.medications").fetchall()]
    con.execute("create temp table drug_names as select unnest(?::text[]) as description, unnest(?::text[]) as generic",
                [names, [generic_name(name) for name in names]])
    con.execute("alter table raw.medications add column drug text")
    rows = con.execute("""update raw.medications m set drug = d.generic
                          from drug_names d where d.description = m.DESCRIPTION""").fetchone()[0]
    add_to_report(con, "medications", "generic drug name", "changed", rows)


def build_clean_tables(con) -> None:
    con.execute("create schema clean")
    con.execute("""create table clean.patients as
        select Id as patient_id, BIRTHDATE::date as birth_date, DEATHDATE::date as death_date,
               GENDER as gender, RACE as race, ETHNICITY as ethnicity
        from raw.patients""")
    # Age is worked out now, on real dates: leap days could change it once dates are shifted.
    for table, name, extra in [("diagnoses", "conditions", "r.DESCRIPTION as description"),
                               ("drugs", "medications", "r.drug")]:
        con.execute(f"""create table clean.{table} as
            select r.PATIENT as patient_id, r.START::date as start_date, r.STOP::date as stop_date, r.stop_status,
                   date_part('year', age(r.START::date, p.birth_date))::integer as age_at_start, r.CODE as code, {extra}
            from raw.{name} r join clean.patients p on p.patient_id = r.PATIENT""")
    con.execute("""create table clean.labs as
        select PATIENT as patient_id, DATE::date as date, CODE as code, DESCRIPTION as description,
               number as value, UNITS as unit
        from raw.observations""")
