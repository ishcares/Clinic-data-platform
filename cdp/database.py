"""Opens the private database. Only the question log ever needs to write to it."""
from pathlib import Path

import duckdb

from cdp.guard import has_log

DATABASE = "private.duckdb"


def open_database(out: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    path = out / DATABASE
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found. Run the pipeline first")
    con = duckdb.connect()
    attach(con, path, read_only=read_only)
    if not has_log(con, "private", column="asked_for"):
        con.close()
        raise FileNotFoundError(f"{path} was made by an older version. Run the pipeline again")
    return con


def attach(con: duckdb.DuckDBPyConnection, path: Path, name: str = "private", read_only: bool = False) -> None:
    safe_path = str(path).replace("'", "''")
    con.execute(f"attach '{safe_path}' as {name} {'(read_only)' if read_only else ''}")
