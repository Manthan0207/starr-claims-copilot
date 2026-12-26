"""File storage: Supabase in the cloud, a local folder on-prem."""

import hashlib
import hmac
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

from app.config import get_settings
from app.services.fetch import MAX_BYTES

LINK_SECONDS = 3600


class StorageError(Exception):
    """A file could not be saved or loaded."""


@dataclass(frozen=True)
class UploadTarget:
    """Where the browser should send a file."""

    url: str
    path: str


class Storage(Protocol):
    def save(self, path: str, content: bytes, content_type: str) -> None: ...

    def load(self, path: str) -> bytes: ...

    def view_urls(self, paths: list[str]) -> dict[str, str]: ...

    def upload_target(self, path: str) -> UploadTarget: ...


class SupabaseStorage:
    def __init__(self, url: str, key: str, bucket: str):
        self._base = f"{url.rstrip('/')}/storage/v1"
        self._bucket = bucket
        self._http = httpx.Client(
            headers={"apikey": key, "Authorization": f"Bearer {key}"},
            timeout=30,
            transport=httpx.HTTPTransport(retries=3),
        )

    def _request(self, method: str, path: str, **options) -> httpx.Response:
        try:
            response = self._http.request(method, f"{self._base}{path}", **options)
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise StorageError(f"Storage request failed: {type(error).__name__}") from error
        return response

    def ensure_bucket(self) -> None:
        """Create the private bucket, or bring an existing one to the same settings."""
        body = {"public": False, "file_size_limit": MAX_BYTES}
        response = self._http.get(f"{self._base}/bucket/{self._bucket}")
        if response.status_code == 200:
            self._request("PUT", f"/bucket/{self._bucket}", json=body)
        else:
            names = {"id": self._bucket, "name": self._bucket}
            self._request("POST", "/bucket", json=names | body)

    def save(self, path: str, content: bytes, content_type: str) -> None:
        headers = {"Content-Type": content_type, "x-upsert": "true"}
        self._request(
            "POST", f"/object/{self._bucket}/{quote(path)}", content=content, headers=headers
        )

    def load(self, path: str) -> bytes:
        return self._request("GET", f"/object/{self._bucket}/{quote(path)}").content

    def view_urls(self, paths: list[str]) -> dict[str, str]:
        if not paths:
            return {}
        body = {"expiresIn": LINK_SECONDS, "paths": paths}
        signed = self._request("POST", f"/object/sign/{self._bucket}", json=body).json()
        return {
            item["path"]: self._base + item["signedURL"] for item in signed if item.get("signedURL")
        }

    def upload_target(self, path: str) -> UploadTarget:
        route = f"/object/upload/sign/{self._bucket}/{quote(path)}"
        signed = self._request("POST", route, json={}).json()
        return UploadTarget(self._base + signed["url"], path)


class LocalStorage:
    """Keeps files on disk and serves them through signed links on this server."""

    def __init__(self, root: Path, secret: str):
        self._root = root.resolve()
        self._secret = secret.encode()

    def _file(self, path: str) -> Path:
        target = (self._root / path).resolve()
        if not target.is_relative_to(self._root):
            raise StorageError("Invalid path")
        return target

    def save(self, path: str, content: bytes, content_type: str) -> None:
        target = self._file(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    def load(self, path: str) -> bytes:
        try:
            return self._file(path).read_bytes()
        except OSError as error:
            raise StorageError("File not found") from error

    def sign(self, action: str, path: str, expires: int) -> str:
        message = f"{action}|{path}|{expires}".encode()
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()

    def is_valid(self, action: str, path: str, expires: int, signature: str) -> bool:
        fresh = expires > time.time()
        return fresh and hmac.compare_digest(self.sign(action, path, expires), signature)

    def _link(self, action: str, path: str) -> str:
        expires = int(time.time()) + LINK_SECONDS
        signature = self.sign(action, path, expires)
        return f"/api/files/{quote(path)}?expires={expires}&signature={signature}"

    def view_urls(self, paths: list[str]) -> dict[str, str]:
        return {path: self._link("view", path) for path in paths}

    def upload_target(self, path: str) -> UploadTarget:
        return UploadTarget(self._link("upload", path), path)


@lru_cache
def get_storage() -> SupabaseStorage | LocalStorage:
    settings = get_settings()
    if settings.storage_backend == "supabase":
        key = settings.supabase_secret_key.get_secret_value()
        return SupabaseStorage(settings.supabase_url, key, settings.storage_bucket)
    return LocalStorage(settings.local_storage_dir, settings.app_secret.get_secret_value())
