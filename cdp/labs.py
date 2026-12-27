"""One unit per lab test. The units and conversions are in the reference folder, not in the code."""
from pathlib import Path

import duckdb

from cdp.rules import add_to_report, reject

REFERENCE = Path(__file__).parent / "reference"


def use_one_unit_per_lab(con: duckdb.DuckDBPyConnection) -> None:
    load_reference(con)
    read_numbers(con)
    add_units_for_new_labs(con)
    fix_units(con)
    lab = "select o.line from raw.observations o join lab_units u on u.code = o.CODE where o.number is not null and"
    reject(con, "observations", "wrong unit", "this unit cannot be converted for this lab",
           f"line in ({lab} o.UNITS is distinct from u.unit)")
    reject(con, "observations", "impossible lab value", "the value is outside the possible range for this lab",
           f"line in ({lab} (o.number < u.min_value or o.number > u.max_value))")


def load_reference(con) -> None:
    con.execute("create temp table lab_units (code text, description text, unit text, min_value double, max_value double)")
    con.execute("""create temp table unit_fixes (code text, from_unit text, min_value double, max_value double,
                   factor double, "offset" double, decimals integer, reason text)""")
    for table in ["lab_units", "unit_fixes"]:
        con.execute(f"copy {table} from '{(REFERENCE / table).as_posix().replace(chr(39), chr(39) * 2)}.csv' (header true)")


def read_numbers(con) -> None:
    is_number_lab = "(TYPE = 'numeric' or CODE in (select code from lab_units))"
    # isfinite, because "nan" counts as a number and would pass a check like "above 5.7".
    reject(con, "observations", "not a number", "this lab needs a number but VALUE is not one",
           f"{is_number_lab} and not coalesce(isfinite(try_cast(VALUE as double)), false)")
    con.execute("alter table raw.observations add column number double")
    con.execute(f"update raw.observations set number = VALUE::double where {is_number_lab}")


def add_units_for_new_labs(con) -> None:
    """A lab missing from the reference list uses whichever unit is most common in this folder."""
    con.execute("""insert into lab_units (code, unit) select CODE, mode(UNITS) from raw.observations
                   where number is not null and CODE not in (select code from lab_units) group by CODE""")


def fix_units(con) -> None:
    con.execute("""create temp table fixed as
        select o.line, round(o.number * f.factor + f."offset", f.decimals) as number, u.unit, f.reason
        from raw.observations o
        join unit_fixes f on f.code = o.CODE and f.from_unit = o.UNITS
             and o.number between coalesce(f.min_value, -1e300) and coalesce(f.max_value, 1e300)
        join lab_units u on u.code = o.CODE""")
    con.execute("update raw.observations o set number = f.number, UNITS = f.unit from fixed f where f.line = o.line")
    for reason, rows in con.execute("select reason, count(*) from fixed group by reason order by 2 desc").fetchall():
        add_to_report(con, "observations", reason, "changed", rows)
