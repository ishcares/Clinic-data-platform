"""Command line: python -m cdp run --data <folder>"""
import json
import secrets
from pathlib import Path
from typing import Annotated, Optional

import duckdb
import typer
from pydantic import ValidationError

from cdp.guard import ANSWERED, Answer, ask, read_log
from cdp.ingest import BadFolder
from cdp.pipeline import AnswerChanged, open_database, run_pipeline
from cdp.privacy import BadKey, read_key
from cdp.question import Question, load_question

app = typer.Typer(add_completion=False, help="Mini Clinical Data Platform", pretty_exceptions_show_locals=False)
EXAMPLES_SHOWN = 5
DATABASE_BUSY = "another program is using the database. Try again in a moment"
DEFAULT_QUESTION = Path(__file__).parent.parent / "questions" / "metformin_hba1c.toml"


@app.command()
def run(
    data: Annotated[Path, typer.Option(help="Folder with the four CSV files")],
    out: Annotated[Path, typer.Option(help="Where the private database and reports go")] = Path("output"),
    question: Annotated[Path, typer.Option(help="Settings file with the research question")] = DEFAULT_QUESTION,
):
    """Clean the data, make it private, report what changed and answer the research question."""
    try:
        asked = load_question(question)
        run_pipeline(data, out, asked, read_key())
        con = open_database(out)
    except ValidationError as error:
        stop(explain(error))
    except duckdb.IOException:
        stop(DATABASE_BUSY)
    except (BadFolder, BadKey, AnswerChanged, OSError, ValueError) as error:
        stop(str(error))
    show_rule_report(con)
    show_rejected(con, out)
    typer.echo("Same patients match before and after date shifting: yes")
    typer.echo(f"\n{asked.text}")
    show_answer(ask(con, asked))


@app.command()
def count(
    diagnosis: Annotated[Optional[str], typer.Option(help="SNOMED code")] = None,
    drug: Annotated[Optional[str], typer.Option(help="Generic drug name")] = None,
    lab: Annotated[Optional[str], typer.Option(help="LOINC code")] = None,
    above: Annotated[Optional[float], typer.Option(help="Lab value above this")] = None,
    below: Annotated[Optional[float], typer.Option(help="Lab value below this")] = None,
    lab_timing: Annotated[str, typer.Option(help="any, before or after the start day")] = "any",
    min_age: Annotated[Optional[int], typer.Option(help="Youngest age on the start day")] = None,
    out: Annotated[Path, typer.Option(help="Folder with the private database")] = Path("output"),
):
    """Count patients. The start day is the first day of the drug or, with no drug, of the diagnosis."""
    try:
        asked = Question(diagnosis=diagnosis, drug=drug, lab=lab, above=above, below=below,
                         lab_timing=lab_timing, min_age=min_age)
        show_answer(ask(open_database(out), asked))
    except ValidationError as error:
        stop(explain(error))
    except duckdb.IOException:
        stop(DATABASE_BUSY)
    except OSError as error:
        stop(str(error))


@app.command()
def audit_log(out: Annotated[Path, typer.Option(help="Folder with the private database")] = Path("output")):
    """For the data owner only: every question asked, and why it was refused. The web API does not have this."""
    try:
        log = read_log(open_database(out))
    except duckdb.IOException:
        stop(DATABASE_BUSY)
    except OSError as error:
        stop(str(error))
    for asked_at, decision, question in log:
        typer.echo(f"{asked_at:%Y-%m-%d %H:%M:%S}  {'ANSWERED' if decision == ANSWERED else 'REFUSED'}")
        typer.echo(f"  Question: {settings_in_words(question)}")
        if decision != ANSWERED:
            typer.echo(f"  Reason: {decision}")
    typer.echo(f"{len(log)} questions asked")


@app.command()
def serve(
    out: Annotated[Path, typer.Option(help="Folder with the private database")] = Path("output"),
    port: Annotated[int, typer.Option(help="Port on this computer")] = 8000,
):
    """Start the web API. Only this computer can reach it."""
    import uvicorn  # loaded here because it is slow, and no other command needs it

    from cdp.api import create_app

    try:
        web = create_app(out)
    except OSError as error:
        stop(str(error))
    uvicorn.run(web, host="127.0.0.1", port=port)


@app.command()
def new_key():
    """Print a new random secret key."""
    typer.echo(secrets.token_hex(32))


def stop(message: str) -> None:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(1)


def explain(error: ValidationError) -> str:
    return "; ".join(f"{' '.join(str(part) for part in e['loc'])} {e['msg']}".strip() for e in error.errors())


def settings_in_words(question: str) -> str:
    settings = json.loads(question)
    del settings["text"]
    if "lab" not in settings:
        del settings["lab_timing"]
    # json.dumps keeps each value on one line, so nobody can type a drug name that looks like a new log entry.
    return ", ".join(f"{name.replace('_', ' ')} {json.dumps(value)}" for name, value in settings.items())


def show_answer(answer: Answer) -> None:
    typer.echo("REFUSED" if answer.refused else f"ANSWER: {answer.count} patients")


def show_rule_report(con: duckdb.DuckDBPyConnection) -> None:
    typer.echo("RULES REPORT")
    report = con.execute("select file, rule, action, rows from private.rule_report order by step").fetchall()
    for file, rule, action, rows in report:
        if rows:
            typer.echo(f"  {file:18}{rows:>10,} {action:9}{rule}")
    found = {rule for _, rule, _, rows in report if rows}
    nothing_found = dict.fromkeys(rule for _, rule, _, _ in report if rule not in found)
    typer.echo(f"  Checked, nothing found: {', '.join(nothing_found)}\n")


def show_rejected(con: duckdb.DuckDBPyConnection, out: Path) -> None:
    rejected = con.execute("select file, line, reason from private.rejected_rows order by file, line").fetchall()
    if not rejected:
        typer.echo("No rows removed")
        return
    typer.echo(f"WARNING: {len(rejected):,} rows removed, all listed in {out / 'rejected_rows.csv'}. For example:")
    for file, line, reason in rejected[:EXAMPLES_SHOWN]:
        typer.echo(f"  {file} line {line}: {reason}")


if __name__ == "__main__":
    app()
