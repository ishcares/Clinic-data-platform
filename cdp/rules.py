"""How a cleaning rule removes or changes rows. Nothing is removed without a log line, or changed without a count."""
import duckdb


def reject(con: duckdb.DuckDBPyConnection, name: str, rule: str, reason: str, condition: str) -> None:
    """Log every row that matches the condition, then remove it."""
    con.execute(f"create or replace temp table bad as select line from raw.{name} where {condition}")
    con.execute("insert into rejected_rows select ?, line, ?, ? from bad", [f"{name}.csv", rule, reason])
    con.execute(f"delete from raw.{name} where line in (select line from bad)")
    add_to_report(con, name, rule, "removed", con.execute("select count(*) from bad").fetchone()[0])


def change(con: duckdb.DuckDBPyConnection, name: str, rule: str, assignment: str, condition: str) -> None:
    """Change every row that matches the condition, and count them."""
    rows = con.execute(f"update raw.{name} set {assignment} where {condition}").fetchone()[0]
    add_to_report(con, name, rule, "changed", rows)


def add_to_report(con: duckdb.DuckDBPyConnection, name: str, rule: str, action: str, rows: int) -> None:
    con.execute("insert into rule_report select count(*) + 1, ?, ?, ?, ? from rule_report",
                [f"{name}.csv", rule, action, rows])
