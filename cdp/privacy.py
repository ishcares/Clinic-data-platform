"""Step 4: swap real patient IDs for made-up ones, shift every date, and leave out everything that identifies."""
import hashlib
import hmac
import os

import duckdb

from cdp.question import OLDEST_AGE
from cdp.rules import add_to_report

KEY_NAME = "CDP_SECRET_KEY"
MIN_KEY_LENGTH = 32
MAX_SHIFT_DAYS = 365


class BadKey(Exception):
    """The secret key is missing or too short."""


def read_key() -> bytes:
    key = os.environ.get(KEY_NAME, "").strip()
    if len(key) < MIN_KEY_LENGTH:
        raise BadKey(f"{KEY_NAME} needs at least {MIN_KEY_LENGTH} characters. "
                     f"In PowerShell: $env:{KEY_NAME} = python -m cdp new-key")
    return key.encode()


def keyed_hash(key: bytes, purpose: str, patient_id: str) -> str:
    # HMAC, not a plain hash: without the key, nobody can hash a known ID and look for a match.
    return hmac.new(key, f"{purpose}:{patient_id}".encode(), hashlib.sha256).hexdigest()


def made_up_id(key: bytes, patient_id: str) -> str:
    return "P" + keyed_hash(key, "id", patient_id)[:16]


def shift_days(key: bytes, patient_id: str) -> int:
    """1 to 365 days, always backwards, so no shifted date lands in the future."""
    return int(keyed_hash(key, "shift", patient_id), 16) % MAX_SHIFT_DAYS + 1


def build_private_tables(con: duckdb.DuckDBPyConnection, key: bytes) -> None:
    """Copy into the attached "private" database only the columns named here. Anything not named stays behind."""
    ids = [row[0] for row in con.execute("select patient_id from clean.patients").fetchall()]
    con.execute("create or replace temp table id_map (real_id text primary key, fake_id text unique, days integer)")
    con.execute("insert into id_map select unnest(?::text[]), unnest(?::text[]), unnest(?::integer[])",
                [ids, [made_up_id(key, i) for i in ids], [shift_days(key, i) for i in ids]])

    # HIPAA Safe Harbor groups ages 90 and over, so a birth date that shows such an age is never written.
    # The shifted dates are checked too, because shifting makes a living patient look up to a year older.
    con.execute(f"""create or replace temp table oldest as
        select t.patient_id from clean.patients t join id_map m on m.real_id = t.patient_id
        where t.birth_date + interval {OLDEST_AGE} year <= coalesce(t.death_date, current_date)
           or t.birth_date - m.days + interval {OLDEST_AGE} year <= coalesce(t.death_date - m.days, current_date)""")
    hidden = con.execute("select count(*) from oldest").fetchone()[0]
    add_to_report(con, "patients", f"birth date hidden, age {OLDEST_AGE} or over", "changed", hidden)

    # Sorting by made-up ID hides the original row order.
    con.execute("""create table private.patients as
        select m.fake_id as patient_id,
               case when t.patient_id not in (select patient_id from oldest) then t.birth_date - m.days end as birth_date,
               t.death_date - m.days as death_date, t.gender, t.race, t.ethnicity
        from clean.patients t join id_map m on m.real_id = t.patient_id order by 1""")
    for table, file, name_column in [("diagnoses", "conditions", "description"), ("drugs", "medications", "drug")]:
        con.execute(f"""create table private.{table} as
            select m.fake_id as patient_id, t.start_date - m.days as start_date, t.stop_date - m.days as stop_date,
                   t.stop_status, least(t.age_at_start, {OLDEST_AGE}) as age_at_start, t.code, t.{name_column}
            from clean.{table} t join id_map m on m.real_id = t.patient_id order by 1, 2""")
        grouped = con.execute(f"select count(*) from clean.{table} where age_at_start >= {OLDEST_AGE}").fetchone()[0]
        add_to_report(con, file, f"age {OLDEST_AGE} or over grouped as {OLDEST_AGE}+", "changed", grouped)
    # Lab results written as free text are left out: nobody can promise what they contain.
    con.execute("""create table private.labs as
        select m.fake_id as patient_id, t.date - m.days as date, t.code, t.description, t.value,
               case when t.value is not null then t.unit end as unit
        from clean.labs t join id_map m on m.real_id = t.patient_id order by 1, 2""")
