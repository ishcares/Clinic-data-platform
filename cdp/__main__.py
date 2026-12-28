"""Command line: python -m cdp run --data <folder>"""
import json
import secrets
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Optional

import duckdb
import typer
from pydantic import ValidationError

from cdp.database import open_database
from cdp.funnel import NOT_SHARED, Step, ask_funnel
from cdp.guard import ANSWERED, RESET, Answer, ask, forget_earlier_answers, read_log
from cdp.ingest import BadFolder
from cdp.pipeline import AnswerChanged, run_pipeline
from cdp.privacy import BadKey, read_key
from cdp.profile import BandCounts, Profile, ProfileQuestion, ask_profile
from cdp.question import DEFAULT_QUESTION, Question, load_question
from cdp.trust import RESEARCH_ANSWER, Check

app = typer.Typer(add_completion=False, help="Mini Clinical Data Platform", pretty_exceptions_show_locals=False)
EXAMPLES_SHOWN = 5

# The settings that count and profile share.
Diagnosis = Annotated[Optional[str], typer.Option(help="SNOMED code")]
Drug = Annotated[Optional[str], typer.Option(help="Generic drug name")]
Lab = Annotated[Optional[str], typer.Option(help="LOINC code")]
Above = Annotated[Optional[float], typer.Option(help="Lab value above this")]
Below = Annotated[Optional[float], typer.Option(help="Lab value below this")]
LabTiming = Annotated[str, typer.Option(help="any, before or after the start day")]
MinAge = Annotated[Optional[int], typer.Option(help="Youngest age on the start day")]
Out = Annotated[Path, typer.Option(help="Folder with the private database")]


@app.command()
def run(
    data: Annotated[Path, typer.Option(help="Folder with the four CSV files")],
    out: Annotated[Path, typer.Option(help="Where the private database and reports go")] = Path("output"),
    question: Annotated[Path, typer.Option(help="Settings file with the research question")] = DEFAULT_QUESTION,
):
    """Clean the data, make it private, report what changed and answer the research question."""
    with clear_errors():
        asked = load_question(question)
        checks = run_pipeline(data, out, asked, read_key())
        con = open_database(out)
    show_rule_report(con)
    show_rejected(con, out)
    typer.echo("Same patients match before and after date shifting: yes")
    typer.echo(f"\n{asked.text}")
    answer = ask(con, asked)
    show_answer(answer)
    show_trust_report(checks, answer)
    if any(check.passed is False for check in checks):
        stop("a check failed. Do not share this output")


@app.command()
def count(diagnosis: Diagnosis = None, drug: Drug = None, lab: Lab = None, above: Above = None, below: Below = None,
          lab_timing: LabTiming = "any", min_age: MinAge = None, out: Out = Path("output")):
    """Count patients. The start day is the first day of the drug or, with no drug, of the diagnosis."""
    with clear_errors():
        asked = Question(diagnosis=diagnosis, drug=drug, lab=lab, above=above, below=below,
                         lab_timing=lab_timing, min_age=min_age)
        show_answer(ask(open_database(out), asked))


@app.command()
def profile(diagnosis: Diagnosis = None, drug: Drug = None, lab: Lab = None, above: Above = None, below: Below = None,
            lab_timing: LabTiming = "any", min_age: MinAge = None, out: Out = Path("output")):
    """Summarise the patients who match in wide bands. Takes the same options as count."""
    with clear_errors():
        asked = ProfileQuestion(diagnosis=diagnosis, drug=drug, lab=lab, above=above, below=below,
                                lab_timing=lab_timing, min_age=min_age)
        show_profile(ask_profile(out, asked))


@app.command()
def funnel(diagnosis: Diagnosis = None, drug: Drug = None, lab: Lab = None, above: Above = None, below: Below = None,
           lab_timing: LabTiming = "any", min_age: MinAge = None, out: Out = Path("output")):
    """Show where patients drop off, in rounded counts. Takes the same options as count."""
    with clear_errors():
        asked = Question(diagnosis=diagnosis, drug=drug, lab=lab, above=above, below=below,
                         lab_timing=lab_timing, min_age=min_age)
        show_funnel(ask_funnel(out, asked))


@app.command()
def audit_log(out: Out = Path("output")):
    """For the data owner only: every question asked, and why it was refused. The web API does not have this."""
    with clear_errors():
        log = read_log(open_database(out, read_only=True))
    for asked_at, asked_for, question, decision in log:
        if asked_for == RESET:
            typer.echo(f"{asked_at:%Y-%m-%d %H:%M:%S}  MEMORY CLEARED with audit-reset")
            continue
        typer.echo(f"{asked_at:%Y-%m-%d %H:%M:%S}  {asked_for} {'ANSWERED' if decision == ANSWERED else 'REFUSED'}")
        typer.echo(f"  Question: {settings_in_words(question)}")
        if decision != ANSWERED:
            typer.echo(f"  Reason: {decision}")
    typer.echo(f"{sum(asked_for != RESET for _, asked_for, _, _ in log)} questions asked")


@app.command()
def audit_reset(out: Out = Path("output"),
                yes: Annotated[bool, typer.Option("--yes", help="Do not ask to confirm")] = False):
    """For demos only, by the data owner: make the auditor forget earlier answers. The web API does not have this."""
    with clear_errors():
        open_database(out, read_only=True).close()
    if not yes:
        typer.confirm("For demos only. Attacks that were refused can work again after this. Clear the memory?", abort=True)
    with clear_errors():
        forget_earlier_answers(open_database(out))
    typer.echo("Memory cleared. This is recorded in the audit log")


@app.command()
def serve(out: Out = Path("output"), port: Annotated[int, typer.Option(help="Port on this computer")] = 8000):
    """Start the web API. Only this computer can reach it."""
    import uvicorn  # loaded here because it is slow, and no other command needs it

    from cdp.api import create_app

    with clear_errors():
        web = create_app(out)
    uvicorn.run(web, host="127.0.0.1", port=port)


@app.command()
def new_key():
    """Print a new random secret key."""
    typer.echo(secrets.token_hex(32))


@contextmanager
def clear_errors():
    """Turn an expected problem into one clear line instead of a long traceback."""
    try:
        yield
    except ValidationError as error:
        stop(explain(error))
    except duckdb.IOException:
        stop("another program is using the database. Try again in a moment")
    except (BadFolder, BadKey, AnswerChanged, OSError, ValueError) as error:
        stop(str(error))


def stop(message: str) -> None:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(1)


def explain(error: ValidationError) -> str:
    return "; ".join(f"{' '.join(str(part) for part in e['loc'])} {e['msg'].removeprefix('Value error, ')}".strip() for e in error.errors())


def settings_in_words(question: str) -> str:
    settings = json.loads(question)
    del settings["text"]
    if "lab" not in settings:
        del settings["lab_timing"]
    # json.dumps keeps each value on one line, so nobody can type a drug name that looks like a new log entry.
    return ", ".join(f"{name.replace('_', ' ')} {json.dumps(value)}" for name, value in settings.items())


def show_answer(answer: Answer) -> None:
    typer.echo("REFUSED" if answer.refused else f"ANSWER: {answer.count} patients")


def show_trust_report(checks: list[Check], answer: Answer) -> None:
    try:
        "✅❌➖".encode(sys.stdout.encoding or "ascii")
        marks = {True: "✅", False: "❌", None: "➖"}
    except UnicodeEncodeError:  # some older terminals and files cannot hold these signs
        marks = {True: "PASS", False: "FAIL", None: "SKIP"}
    typer.echo("\nTRUST REPORT, checked on this run")
    for name, passed, detail in checks:
        if name == RESEARCH_ANSWER:
            detail = f"{'refused' if answer.refused else answer.count}, {detail}"
        typer.echo(f"{marks[passed]} {name}: {detail}")


def show_profile(profile: Optional[Profile]) -> None:
    if profile is None:
        typer.echo("REFUSED")
        return
    typer.echo(f"PROFILE of {profile.patients} patients")
    show_bands("Age on the start day", profile.age_on_start_day)
    show_bands("Gender", profile.gender)
    if profile.highest_lab_value is not None:
        show_bands("Highest matching lab value after the start day", profile.highest_lab_value)
    if profile.median_years_to_first_lab is not None:
        typer.echo(f"Median years from the start day to the first matching lab test: {profile.median_years_to_first_lab}")


def show_funnel(steps: Optional[list[Step]]) -> None:
    if steps is None:
        typer.echo(NOT_SHARED)
        return
    typer.echo("Counts are rounded to the nearest 10")
    width = max(len(step.rule) for step in steps)
    for step in steps:
        drop = f"   (drop: {step.drop})" if step.drop else ""
        mark = "  <- biggest drop" if step.biggest_drop else ""
        typer.echo(f"{step.rule:{width}}   {step.patients:9}{drop}{mark}")


def show_bands(title: str, bands: BandCounts) -> None:
    typer.echo(title)
    for name, patients in bands.items():
        typer.echo(f"  {name:14}{patients:>10}")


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
