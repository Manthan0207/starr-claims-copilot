"""Worker, scheduler and local file endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.security import worker_only
from app.db import transaction
from app.services import jobs, pipeline
from app.services.core_link import requeue_unsent
from app.services.fetch import MAX_BYTES
from app.services.storage import LocalStorage, StorageError, get_storage

router = APIRouter(prefix="/api", tags=["internal"])

WORKER_SECONDS = 200
MAX_WORKERS = 3


@router.get("/health")
def health() -> dict[str, Any]:
    with transaction() as db:
        db.execute("select 1")
    return {"status": "ok"}


@router.post("/internal/work", dependencies=[Depends(worker_only)])
def work() -> dict[str, int]:
    # The workers already running also take new jobs, so extra ones would only use memory.
    if jobs.running_count() >= MAX_WORKERS:
        return {"jobs": 0}
    return {"jobs": pipeline.run_worker_with_retries(WORKER_SECONDS)}


@router.get("/internal/daily", dependencies=[Depends(worker_only)])
def daily() -> dict[str, int]:
    """Retry decisions that never reached the core, and keep the database awake."""
    requeued = requeue_unsent()
    return {"requeued": requeued, "jobs": pipeline.run_worker_with_retries(WORKER_SECONDS)}


def _local_storage(action: str, path: str, expires: int, signature: str) -> LocalStorage:
    storage = get_storage()
    if not isinstance(storage, LocalStorage):
        raise HTTPException(404)
    if not storage.is_valid(action, path, expires, signature):
        raise HTTPException(403, "This link has expired")
    return storage


@router.get("/files/{path:path}")
def view_file(path: str, expires: int, signature: str) -> Response:
    try:
        content = _local_storage("view", path, expires, signature).load(path)
    except StorageError as error:
        raise HTTPException(404, "File not found") from error
    headers = {"Cache-Control": "private, max-age=3000"}
    return Response(content, media_type="image/jpeg", headers=headers)


@router.put("/files/{path:path}", status_code=204)
async def upload_file(path: str, expires: int, signature: str, request: Request) -> None:
    storage = _local_storage("upload", path, expires, signature)
    content = bytearray()
    async for chunk in request.stream():
        content += chunk
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "File is larger than 25 MB")
    storage.save(path, bytes(content), "application/octet-stream")
