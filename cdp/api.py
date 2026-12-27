"""The query API on the web. It uses the same ask() as the command line, so the same refusals apply."""
from pathlib import Path
from threading import Lock
from typing import Annotated

import duckdb
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse

from cdp.guard import ask
from cdp.pipeline import open_database
from cdp.question import Question

PAGE = Path(__file__).with_name("page.html")


def create_app(out: Path) -> FastAPI:
    open_database(out).close()  # stop now, not at the first question, if there is no database
    app = FastAPI(title="Mini Clinical Data Platform")
    one_at_a_time = Lock()  # two questions at once could each miss the other in the log

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(PAGE)

    @app.get("/count")
    def count(question: Annotated[Question, Query()]) -> dict[str, int]:
        """Count the patients who match every setting you fill in. The answer may be refused, to protect patients."""
        try:
            with one_at_a_time, open_database(out) as con:
                answer = ask(con, question)
        except duckdb.IOException:
            raise HTTPException(status_code=503, detail="The database is busy. Try again in a moment")
        if answer.refused:
            raise HTTPException(status_code=403, detail="Refused")
        return {"patients": answer.count}

    return app
