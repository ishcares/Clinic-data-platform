"""Command line: python -m cdp run --data <folder>"""
from pathlib import Path
from typing import Annotated

import duckdb
import typer

from cdp.ingest import REQUIRED_COLUMNS, BadFolder, load_folder

app = typer.Typer(add_completion=False, help="Mini Clinical Data Platform")
EXAMPLES_SHOWN = 5


@app.callback()
def main():
    """Mini Clinical Data Platform"""


@app.command()
def run(data: Annotated[Path, typer.Option(help="Folder with the four CSV files")]):
    """Load the four files and report any row that was rejected."""
    con = duckdb.connect()  # in memory, so real names and IDs are never saved to disk
    try:
        load_folder(con, data)
    except BadFolder as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1)
    for name in REQUIRED_COLUMNS:
        rows = con.execute(f"select count(*) from raw.{name}").fetchone()[0]
        typer.echo(f"{name:14}{rows:>12,} rows loaded")
    show_rejected(con)


def show_rejected(con: duckdb.DuckDBPyConnection) -> None:
    rejected = con.execute("select file, line, reason from rejected_rows order by file, line").fetchall()
    if not rejected:
        typer.echo("No rows rejected")
        return
    typer.echo(f"WARNING: {len(rejected):,} rows rejected. The first {min(len(rejected), EXAMPLES_SHOWN)}:")
    for file, line, reason in rejected[:EXAMPLES_SHOWN]:
        typer.echo(f"  {file} line {line}: {reason}")


if __name__ == "__main__":
    app()
