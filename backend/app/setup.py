"""Prepares a new installation: tables, storage, test logins and sample claims.

Run from the backend folder: uv run python -m app.setup --pack
"""

import argparse
import os
import threading

from app.api.security import hash_password
from app.db import migrate, transaction
from app.services import pipeline
from app.services.storage import SupabaseStorage, get_storage

DEFAULT_PASSWORD = "starr-demo-2027"
DEMO_USERS = (
    ("officer@starr.example", "Claims Officer", "officer"),
    ("lead@starr.example", "Team Lead", "lead"),
)


def create_users(password: str | None) -> None:
    """Create the test logins. Existing passwords change only when a new one is given."""
    password_hash = hash_password(password or os.getenv("DEMO_PASSWORD") or DEFAULT_PASSWORD)
    with transaction() as db:
        for email, name, role in DEMO_USERS:
            db.execute(
                "insert into users (email, name, role, password_hash) values (%s, %s, %s, %s)"
                " on conflict (email) do update set password_hash ="
                "   case when %s then excluded.password_hash else users.password_hash end",
                (email, name, role, password_hash, password is not None),
            )


def load_pack() -> int:
    """Queue the client's 60 claims, skipping any that are already loaded."""
    from evals.pack import pack_claims

    storage = get_storage()
    added = 0
    for claim in pack_claims():
        claim_ref = claim["claim_id"]
        with transaction() as db:
            if db.execute("select 1 from claims where claim_ref = %s", (claim_ref,)).fetchone():
                continue
        files = []
        for path in claim["paths"]:
            target = f"pack/{claim_ref}/{path.name}"
            storage.save(target, path.read_bytes(), "application/octet-stream")
            files.append({"name": path.name, "path": target})
        with transaction() as db:
            pipeline.submit_claim(
                db,
                claim_ref=claim_ref,
                policy_number=claim["policy_number"],
                source="pack",
                files=files,
                network=None,
            )
        added += 1
    return added


def process_queue(workers: int) -> None:
    """Work through the queue on this computer."""

    def drain() -> None:
        while pipeline.run_worker(600):
            pass

    threads = [threading.Thread(target=drain) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--password", help="set a new password for the test logins")
    parser.add_argument("--pack", action="store_true", help="load the client's 60 sample claims")
    parser.add_argument("--workers", type=int, default=3)
    options = parser.parse_args()

    print("Migrations applied:", migrate() or "none")
    storage = get_storage()
    if isinstance(storage, SupabaseStorage):
        storage.ensure_bucket()
    create_users(options.password)
    print("Test logins ready:", ", ".join(email for email, _, _ in DEMO_USERS))
    if options.pack:
        print("Claims added:", load_pack())
        process_queue(options.workers)
        with transaction() as db:
            rows = db.execute("select status, count(*) as n from claims group by status")
            print("Claims by status:", {row["status"]: row["n"] for row in rows})


if __name__ == "__main__":
    main()
