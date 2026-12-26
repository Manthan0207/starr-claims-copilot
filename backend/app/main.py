"""Application entry point."""

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.types import Scope

from app.api import auth, claims, eval_hook, internal, reports
from app.config import ROOT, get_settings
from app.services import jobs, pipeline
from app.services.core_link import requeue_unsent

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

RESEND_SECONDS = 3600
WEB_FOLDER = ROOT / "frontend" / "dist"


def _worker_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            pipeline.run_worker(60)
        except Exception:
            logger.exception("Worker error")
        jobs.wait_for_work(2)


class Website(StaticFiles):
    """Serves the website and returns its start page for links such as /claims/123."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404 or path.startswith(("api", "assets")):
                raise
            return await super().get_response("index.html", scope)


def _resend_loop(stop: threading.Event) -> None:
    """Do the daily job of the hosted version on a normal server."""
    while not stop.wait(RESEND_SECONDS):
        try:
            if requeue_unsent():
                jobs.wake_workers()
        except Exception:
            logger.exception("Resend error")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    stop = threading.Event()
    if settings.worker_mode == "thread":
        for _ in range(settings.worker_threads):
            threading.Thread(target=_worker_loop, args=(stop,), daemon=True).start()
        threading.Thread(target=_resend_loop, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Starr Claims Copilot", version="1.0.0", lifespan=lifespan)

for module in (auth, claims, reports, internal):
    app.include_router(module.router)
if get_settings().enable_eval_hook:
    app.include_router(eval_hook.router)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, error: Exception) -> JSONResponse:
    logger.error("Unhandled error on %s", request.url.path, exc_info=error)
    return JSONResponse({"detail": "Something went wrong. Please try again"}, status_code=500)


# Used on-prem, where this server also serves the website.
if WEB_FOLDER.is_dir():
    app.mount("/", Website(directory=WEB_FOLDER, html=True), name="web")
