"""Finds or downloads the client's claims pack."""

import io
import json
import os
import zipfile
from pathlib import Path

import httpx

URL = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832538736-starr_claims_v1.zip"
DATA = Path(__file__).resolve().parents[2] / ".data"


def pack_folder() -> Path:
    if custom := os.getenv("CLAIMS_PACK"):
        return Path(custom)
    folder = DATA / "pack"
    if not (folder / "claims_index.json").exists():
        print("Downloading the claims pack (55 MB)")
        content = httpx.get(URL, timeout=300).raise_for_status().content
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            archive.extractall(folder)
    return folder


def pack_claims() -> list[dict]:
    """Return each claim with its policy number and file paths."""
    folder = pack_folder()
    index = json.loads((folder / "claims_index.json").read_text(encoding="utf-8"))
    return [
        {**claim, "paths": [folder / "claims" / claim["claim_id"] / f for f in claim["files"]]}
        for claim in index
    ]
