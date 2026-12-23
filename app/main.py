"""The app factory. create_app() builds the FastAPI app (its middleware and
static files) and its lifespan: what runs when the server starts and stops.

  start  the databases are made ready (database.init_db: copied from the
         share when this machine has no copy yet, tables created, the
         regular copy to the share started); then the warm-up runs in the
         background and the database import's auto-refresh starts.
  stop   the last changes are copied to the share (database.sync_now).

Nothing of this happens on import: it runs only when a server starts the
app, so importing app.app (a test, a script) touches no database. app.py
adds the pages to the app create_app() returns, as `app`, so `app.app:app`
stays the address run.py and the live server start.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import database as db
from . import db_import

STATIC_DIR = Path(__file__).resolve().parent / "static"


async def no_store_pages(request: Request, call_next):
    # Pages are per-user; without this the browser can show a previous
    # user's cached page (Back button / restored tabs) after switching accounts.
    response = await call_next(request)
    if not request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    elif "v" in request.query_params:
        # ?v=static_version changes on every deploy, so the browser can keep
        # the file instead of re-checking it (a slow network-share read) on every page.
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


def create_app(warm_up: Callable[[], None] | None = None) -> FastAPI:
    """The app, without its pages. `warm_up` runs in a background thread once
    the server has started (app.py's: compile the templates, load each
    survey's records), so no user's first click waits on it."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.init_db()
        if warm_up is not None:
            threading.Thread(target=warm_up, daemon=True, name="warm-up").start()
        db_import.start_auto_refresh()
        yield
        db.sync_now()  # the changes since the last regular copy

    app = FastAPI(title="Asas", lifespan=lifespan)
    app.add_middleware(SessionMiddleware, secret_key=db.get_or_create_session_secret())
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.middleware("http")(no_store_pages)
    return app
