"""Application entry point."""

import logging
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import DataError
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
SAFETY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
# The hosted website gets the same policy from vercel.json.
CONTENT_POLICY = (
    "default-src 'self'; connect-src 'self' https://*.supabase.co;"
    " img-src 'self' https://*.supabase.co; object-src 'none'; base-uri 'none';"
    " form-action 'self'; frame-ancestors 'none'"
)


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
            response = await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404 or path.startswith(("api", "assets")):
                raise
            response = await super().get_response("index.html", scope)
        response.headers["Content-Security-Policy"] = CONTENT_POLICY
        return response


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


@app.middleware("http")
async def add_safety_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    response.headers.update(SAFETY_HEADERS)
    if request.url.path.startswith("/api/"):
        # Medical details must not stay in browser or proxy caches.
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.exception_handler(pipeline.ClaimExistsError)
async def claim_exists(request: Request, error: pipeline.ClaimExistsError) -> JSONResponse:
    return JSONResponse({"detail": "A claim with this number already exists"}, 409)


@app.exception_handler(DataError)
async def invalid_text(request: Request, error: DataError) -> JSONResponse:
    logger.info("Invalid characters sent to %s", request.url.path)
    return JSONResponse({"detail": "The text contains characters that are not allowed"}, 422)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, error: Exception) -> JSONResponse:
    logger.error("Unhandled error on %s", request.url.path, exc_info=error)
    return JSONResponse({"detail": "Something went wrong. Please try again"}, status_code=500)


# Used on-prem, where this server also serves the website.
if WEB_FOLDER.is_dir():
    app.mount("/", Website(directory=WEB_FOLDER, html=True), name="web")
