"""Worker, scheduler and local file endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.security import worker_only
from app.db import transaction
from app.services import jobs, pipeline
from app.services.fetch import MAX_BYTES
from app.services.storage import LocalStorage, StorageError, get_storage

router = APIRouter(prefix="/api", tags=["internal"])

WORKER_SECONDS = 200


@router.get("/health")
def health() -> dict[str, Any]:
    with transaction() as db:
        db.execute("select 1")
    return {"status": "ok"}


@router.post("/internal/work", dependencies=[Depends(worker_only)])
def work() -> dict[str, int]:
    return {"jobs": pipeline.run_worker(WORKER_SECONDS)}


@router.get("/internal/daily", dependencies=[Depends(worker_only)])
def daily() -> dict[str, int]:
    """Retry decisions that never reached the core, and keep the database awake."""
    with transaction() as db:
        unsent = db.execute(
            "update core_outbox set status = 'pending' where status = 'failed'"
            " returning decision_id, claim_id"
        ).fetchall()
        for row in unsent:
            jobs.enqueue(db, "push_core", row["claim_id"], decision_id=str(row["decision_id"]))
    return {"requeued": len(unsent), "jobs": pipeline.run_worker(WORKER_SECONDS)}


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
    return Response(content, media_type="image/jpeg")


@router.put("/files/{path:path}", status_code=204)
async def upload_file(path: str, expires: int, signature: str, request: Request) -> None:
    storage = _local_storage("upload", path, expires, signature)
    content = bytearray()
    async for chunk in request.stream():
        content += chunk
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "File is larger than 25 MB")
    storage.save(path, bytes(content), "application/octet-stream")
