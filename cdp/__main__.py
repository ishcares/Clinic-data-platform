"""Command line: python -m cdp run --data <folder>"""
from pathlib import Path
from typing import Annotated

import duckdb
import typer
from pydantic import ValidationError

from cdp.ingest import REQUIRED_COLUMNS, BadFolder, load_folder
from cdp.normalize import normalize
from cdp.question import load_question, matching_patients

app = typer.Typer(add_completion=False, help="Mini Clinical Data Platform")
EXAMPLES_SHOWN = 5
DEFAULT_QUESTION = Path(__file__).parent.parent / "questions" / "metformin_hba1c.toml"


@app.callback()
def main():
    """Mini Clinical Data Platform"""


@app.command()
def run(
    data: Annotated[Path, typer.Option(help="Folder with the four CSV files")],
    question: Annotated[Path, typer.Option(help="Settings file with the research question")] = DEFAULT_QUESTION,
):
    """Load and clean the four files, report what changed, and answer the research question."""
    con = duckdb.connect()  # in memory, so real names and IDs are never saved to disk
    try:
        asked = load_question(question)
        load_folder(con, data)
    except ValidationError as error:
        stop(explain(error))
    except (BadFolder, OSError, ValueError) as error:
        stop(str(error))
    for name in REQUIRED_COLUMNS:
        rows = con.execute(f"select count(*) from raw.{name}").fetchone()[0]
        typer.echo(f"{name:14}{rows:>12,} rows loaded")
    normalize(con)
    show_rule_report(con)
    show_rejected(con)
    typer.echo(f"\n{asked.text}\nANSWER: {len(matching_patients(con, asked, schema='clean'))} patients")


def stop(message: str) -> None:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(1)


def explain(error: ValidationError) -> str:
    return "; ".join(f"{' '.join(str(part) for part in e['loc'])} {e['msg']}".strip() for e in error.errors())


def show_rule_report(con: duckdb.DuckDBPyConnection) -> None:
    typer.echo("\nRULES REPORT")
    report = con.execute("select file, rule, action, rows from rule_report order by step").fetchall()
    for file, rule, action, rows in report:
        if rows:
            typer.echo(f"  {file:18}{rows:>10,} {action:9}{rule}")
    nothing_found = dict.fromkeys(rule for _, rule, _, rows in report if not rows)
    found = {rule for _, rule, _, rows in report if rows}
    typer.echo(f"  Checked, nothing found: {', '.join(rule for rule in nothing_found if rule not in found)}\n")


def show_rejected(con: duckdb.DuckDBPyConnection) -> None:
    rejected = con.execute("select file, line, reason from rejected_rows order by file, line").fetchall()
    if not rejected:
        typer.echo("No rows removed")
        return
    typer.echo(f"WARNING: {len(rejected):,} rows removed. The first {min(len(rejected), EXAMPLES_SHOWN)}:")
    for file, line, reason in rejected[:EXAMPLES_SHOWN]:
        typer.echo(f"  {file} line {line}: {reason}")


if __name__ == "__main__":
    app()
