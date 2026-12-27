"""The query API on the web. It uses the same ask() as the command line, so the same refusals apply."""
from pathlib import Path
from threading import Lock
from typing import Annotated

import duckdb
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from cdp.database import open_database
from cdp.guard import ask
from cdp.profile import Profile, ProfileQuestion, ask_profile
from cdp.question import DEFAULT_QUESTION, Question, load_question

PAGE = Path(__file__).with_name("page.html")


def create_app(out: Path) -> FastAPI:
    open_database(out).close()  # stop now, not at the first question, if there is no database
    app = FastAPI(title="Mini Clinical Data Platform")
    one_at_a_time = Lock()  # two questions at once could each miss the other in the log

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(PAGE)

    @app.get("/example", include_in_schema=False)
    def example() -> Question:
        """The research question's settings, for the "Load example" button. Not an answer."""
        return load_question(DEFAULT_QUESTION)

    @app.get("/count")
    def count(question: Annotated[Question, Query()]) -> dict[str, int]:
        """Count the patients who match every setting you fill in. The answer may be refused, to protect patients."""
        with one_at_a_time, open_database(out) as con:
            answer = ask(con, question)
        if answer.refused:
            raise HTTPException(status_code=403, detail="Refused")
        return {"patients": answer.count}

    @app.get("/profile", response_model_exclude_none=True)
    def profile(question: Annotated[ProfileQuestion, Query()]) -> Profile:
        """Summarise the patients who match, in wide bands. Small bands are suppressed, and all of it may be refused."""
        with one_at_a_time:
            found = ask_profile(out, question)
        if found is None:
            raise HTTPException(status_code=403, detail="Refused")
        return found

    @app.exception_handler(duckdb.IOException)
    def database_busy(request: Request, error: duckdb.IOException) -> JSONResponse:
        return JSONResponse({"detail": "The database is busy. Try again in a moment"}, status_code=503)

    return app
