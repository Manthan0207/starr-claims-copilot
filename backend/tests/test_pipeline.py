"""End-to-end tests on a real database, with OCR, downloads and the core system faked."""

import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.security import hash_password
from app.config import get_settings
from app.core.soap import CoreStatus, CoreUnavailableError, PolicyNotFoundError, Submission
from app.extraction import ocr
from app.llm import chat
from app.llm.gemini import ModelUnavailableError
from app.main import Website, app
from app.rules.models import Plan, Policy
from app.services import core_link, jobs, pipeline, storage
from tests.helpers import bill_rows, discharge_rows, page, shop_rows

POLICY = Policy(
    "STH2400001", Plan.SENIOR, "Asha Rao", 66, "F", date(1960, 6, 1), 500_000, date(2020, 1, 1)
)


class FakeCore:
    def __init__(self):
        self.policy_error: Exception | None = None
        self.sent: dict[str, tuple] = {}

    def get_policy(self, number):
        if self.policy_error:
            raise self.policy_error
        return POLICY

    def submit_decision(self, claim, decision, amount, remarks, request_id):
        self.sent.setdefault(request_id, (claim, decision, amount))
        return Submission("REF1", "ACCEPTED")

    def get_claim_status(self, claim):
        amount = list(self.sent.values())[-1][2]
        return CoreStatus("ACCEPTED", "REF1", str(amount))


@pytest.fixture
def core(monkeypatch):
    fake = FakeCore()
    monkeypatch.setattr(core_link, "get_core", lambda: fake)
    return fake


@pytest.fixture
def files(monkeypatch):
    """Map each file link to the rows printed on its page."""
    from PIL import Image

    pages: dict[str, list] = {}

    def fake_download(url):
        if pages[url] == "missing":
            raise jobs.PermanentError("File link returned 404")
        return url.encode()

    def fake_load(content):
        image = Image.new("RGB", (10, 10))
        image.info["url"] = content.decode()
        return [image]

    monkeypatch.setattr(pipeline, "download", fake_download)
    monkeypatch.setattr(ocr, "load_pages", fake_load)
    monkeypatch.setattr(ocr, "read_page", lambda image, **_: page(pages[image.info["url"]]))
    return pages


@pytest.fixture
def client(db, core, files):
    with db() as connection:
        connection.execute(
            "insert into users (email, name, role, password_hash) values (%s, %s, %s, %s)",
            ("officer@test", "Officer", "officer", hash_password("pw")),
        )
    with TestClient(app) as test_client:
        yield test_client


def submit(client, files, claim="CLM1", network=True, bill=None, discharge=None, age="66 / F"):
    dates = {"age": age}
    bill, discharge = bill or {}, discharge or {}
    links = [f"https://files.test/{claim}/bill.pdf", f"https://files.test/{claim}/summary.pdf"]
    files[links[0]] = bill_rows(**{**dates, **bill})
    files[links[1]] = discharge_rows(**{"age": "66 years", **discharge})
    body = {"claim_id": claim, "policy_number": "STH2400001", "files": links, "network": network}
    response = client.post("/api/eval/claims", json=body)
    assert set(response.json()) == {"status_url"}
    return response.json()["status_url"]


def finish(client, url):
    pipeline.run_worker(30)
    return client.get(url).json()


def log_in(client):
    login = {"email": "officer@test", "password": "pw"}
    assert client.post("/api/auth/login", json=login).status_code == 200


def test_hook_shape_and_result(client, files):
    url = submit(client, files)
    assert client.get(url).json() == {"status": "queued", "result": None}
    assert finish(client, url) == {
        "status": "ready",
        "result": {
            "decision": "partial",
            "payable_amount": 12_000,
            "claim_type": "inpatient",
            "fields": {
                "patient_name": "Asha Rao",
                "admission_date": "2026-11-01",
                "discharge_date": "2026-11-03",
                "diagnosis": "Dengue fever",
                "total_billed": 15_250,
            },
            "fraud_flags": [],
        },
    }


def test_hook_applies_2027_rules(client, files):
    day = {"admitted": "2027-01-04", "discharged": "2027-01-04"}
    bill = {**day, "room": "Single room @ Rs 10,000/day x 1"}
    result = finish(client, submit(client, files, network=False, bill=bill, discharge=day))
    assert result["result"]["claim_type"] == "daycare"
    assert result["result"]["payable_amount"] == 10_500


def test_duplicate_across_claims_but_not_on_resend(client, files):
    first = finish(client, submit(client, files, "CLM1"))
    second = finish(client, submit(client, files, "CLM2"))
    again = finish(client, submit(client, files, "CLM1"))
    assert first["result"]["fraud_flags"] == again["result"]["fraud_flags"] == []
    assert second["result"]["fraud_flags"] == ["duplicate_bill"]
    assert second["result"]["decision"] == "query"


def test_missing_file_becomes_a_query(client, files):
    url = submit(client, files)
    files["https://files.test/CLM1/summary.pdf"] = "missing"
    result = finish(client, url)
    assert (result["status"], result["result"]["decision"]) == ("ready", "query")


def test_unknown_policy_is_sent_to_an_officer(client, files, core):
    core.policy_error = PolicyNotFoundError("POLICY_NOT_FOUND")
    result = finish(client, submit(client, files))
    assert (result["status"], result["result"]["decision"]) == ("ready", "query")


def test_core_outage_retries_then_fails_clearly(client, files, core, db):
    core.policy_error = CoreUnavailableError("CORE_UNAVAILABLE")
    url = submit(client, files)
    for _ in range(jobs.MAX_ATTEMPTS):
        pipeline.run_worker(30)
        with db() as connection:
            connection.execute("update jobs set run_after = now()")
    assert client.get(url).json() == {"status": "failed", "result": None}


def test_stopped_worker_is_replaced(client, files, db):
    url = submit(client, files)
    taken = jobs._take()
    pipeline.run_worker(30)
    assert client.get(url).json()["status"] != "ready"
    with db() as connection:
        connection.execute(
            "update jobs set locked_until = now() - interval '1 second' where id = %s",
            (taken["id"],),
        )
    assert finish(client, url)["status"] == "ready"


def test_new_claims_run_before_bulk_loaded_ones(client, files, db):
    submit(client, files, "BULK")
    with db() as connection:
        connection.execute("update jobs set priority = priority + %s", (jobs.BULK_DELAY,))
    submit(client, files, "CLM1")
    first = jobs._take()
    with db() as connection:
        found = connection.execute(
            "select claim_ref from claims where id = %s", (first["claim_id"],)
        ).fetchone()
    assert found["claim_ref"] == "CLM1"


def test_officer_override_reaches_the_core_once(client, files, core, db):
    log_in(client)
    finish(client, submit(client, files))
    claim_id = client.get("/api/claims").json()["items"][0]["id"]
    detail = client.get(f"/api/claims/{claim_id}").json()
    body = {
        "adjudication_id": detail["adjudication"]["id"],
        "decision": "partial",
        "payable_amount": 11_000,
    }
    url = f"/api/claims/{claim_id}/decision"
    assert client.post(url, json=body).status_code == 422
    saved = client.post(url, json={**body, "reason": "Duplicate pharmacy item removed"})
    assert saved.json()["is_override"] is True
    pipeline.run_worker(30)
    with db() as connection:
        connection.execute("update jobs set status = 'queued' where kind = 'push_core'")
    pipeline.run_worker(30)
    assert list(core.sent.values()) == [("CLM1", "partial", 11_000)]
    changed = {**body, "reason": "Changed my mind"}
    assert client.post(url, json=changed).status_code == 403
    after = client.get(f"/api/claims/{claim_id}").json()
    assert after["decisions"][0]["core_status"] == "confirmed"
    actions = [entry["action"] for entry in after["audit"]]
    assert "decision_overridden" in actions and "core_confirmed" in actions


def test_unknown_network_must_be_set_before_paying(client, files):
    log_in(client)
    day = {"admitted": "2027-02-01", "discharged": "2027-02-03"}
    finish(client, submit(client, files, network=None, bill=day, discharge=day))
    claim_id = client.get("/api/claims").json()["items"][0]["id"]

    def pay():
        found = client.get(f"/api/claims/{claim_id}").json()["adjudication"]
        body = {
            "adjudication_id": found["id"],
            "decision": found["result"]["decision"],
            "payable_amount": found["result"]["payable_amount"],
        }
        return client.post(f"/api/claims/{claim_id}/decision", json=body)

    assert pay().status_code == 409
    assert client.put(f"/api/claims/{claim_id}/network", json={"network": False}).status_code == 204
    assert (
        client.get(f"/api/claims/{claim_id}").json()["adjudication"]["result"]["payable_amount"]
        == 10_500
    )
    assert pay().status_code == 201

    # The next claim from the same hospital does not ask again.
    other = {**day, "number": "APO/2027/20002", "discharged": "2027-02-04"}
    result = finish(
        client, submit(client, files, "CLM2", network=None, bill=other, discharge=other)
    )
    saved = next(c for c in client.get("/api/claims").json()["items"] if c["claim_ref"] == "CLM2")
    assert saved["network"] is False
    assert result["result"]["payable_amount"] == 10_500


def test_audit_log_cannot_be_changed(client, files, db):
    submit(client, files)
    with pytest.raises(Exception, match="append-only"), db() as connection:
        connection.execute("delete from audit_log")


def test_workbench_needs_a_login(client):
    for path in ("/api/claims", "/api/metrics", "/api/audit"):
        assert client.get(path).status_code == 401
    assert client.post("/api/internal/work").status_code == 403


def test_explanation_is_retried_when_the_model_is_busy(client, files, db, monkeypatch):
    def busy(*args):
        raise ModelUnavailableError("busy")

    monkeypatch.setattr(pipeline, "explain", busy)
    monkeypatch.setattr(pipeline, "is_enabled", lambda: True)
    monkeypatch.setattr(pipeline, "read_with_model", busy)
    assert finish(client, submit(client, files))["status"] == "ready"
    with db() as connection:
        job = connection.execute(
            "select status, run_after > now() + interval '30 seconds' as waits from jobs"
            " where kind = 'explain'"
        ).fetchone()
        saved = connection.execute("select source, items from explanations").fetchone()
    assert job == {"status": "queued", "waits": True}
    assert saved["source"] == "rules" and saved["items"]["clauses"]


def test_website_links_open_directly(tmp_path):
    (tmp_path / "index.html").write_text("start page")
    site = FastAPI()
    site.mount("/", Website(directory=tmp_path, html=True))
    with TestClient(site) as browser:
        assert browser.get("/claims/123").text == "start page"
        assert browser.get("/api/unknown").status_code == 404


def test_reports_load(client, files):
    log_in(client)
    finish(client, submit(client, files))
    metrics = client.get("/api/metrics").json()
    assert metrics["totals"]["claims"] == 1
    assert json.dumps(client.get("/api/audit").json())


def test_resubmitted_claim_is_not_calculated_before_its_pages_are_read(client, files, db):
    url = submit(client, files)
    claim_id = url.rsplit("/", 1)[-1]
    pipeline.run_adjudication(claim_id, actor="test")
    assert client.get(url).json()["status"] == "queued"
    assert finish(client, url)["result"]["payable_amount"] > 0


def test_page_is_read_again_when_the_model_was_busy(client, files, db, monkeypatch):
    def busy(*args):
        raise ModelUnavailableError("busy")

    monkeypatch.setattr(pipeline, "is_enabled", lambda: True)
    monkeypatch.setattr(pipeline, "read_with_model", busy)
    files_before = {"total": "99,999.00"}
    finish(client, submit(client, files, bill=files_before))
    with db() as connection:
        saved = connection.execute("select payload->>'reader' as reader from page_cache").fetchall()
        readers = connection.execute("select reader from pages").fetchall()
    assert {row["reader"] for row in saved} == {"ocr"}
    assert pipeline.UNCONFIRMED in {row["reader"] for row in readers}


def test_unrecognised_page_is_pointed_out(client, files):
    log_in(client)
    link = "https://files.test/CLM1/other.pdf"
    submit(client, files)
    files[link] = [("Hospital canteen menu",)]
    body = {
        "claim_id": "CLM1",
        "policy_number": "STH2400001",
        "files": [*files],
        "network": True,
    }
    finish(client, client.post("/api/eval/claims", json=body).json()["status_url"])
    claim_id = client.get("/api/claims").json()["items"][0]["id"]
    notes = client.get(f"/api/claims/{claim_id}").json()["adjudication"]["result"]["notes"]
    assert any("not recognised" in note for note in notes)


def _decide(client, claim_id, decision, amount, reason="Checked with the hospital"):
    found = client.get(f"/api/claims/{claim_id}").json()["adjudication"]
    body = {
        "adjudication_id": found["id"],
        "decision": decision,
        "payable_amount": amount,
        "reason": reason,
    }
    return client.post(f"/api/claims/{claim_id}/decision", json=body)


def test_old_decision_is_never_sent_after_a_newer_one(client, files, db, core):
    log_in(client)
    finish(client, submit(client, files))
    claim_id = client.get("/api/claims").json()["items"][0]["id"]
    assert _decide(client, claim_id, "query", 100).status_code == 201
    # The officer who asked for an investigation can record its result.
    assert _decide(client, claim_id, "partial", 200).status_code == 201
    assert _decide(client, claim_id, "partial", 300).status_code == 403
    pipeline.run_worker(30)
    assert [sent[2] for sent in core.sent.values()] == [200]
    with db() as connection:
        rows = connection.execute("select status from core_outbox order by updated_at").fetchall()
    assert {row["status"] for row in rows} == {"superseded", "confirmed"}


def test_resubmission_keeps_a_decision_on_its_way_to_the_core(client, files, core):
    log_in(client)
    finish(client, submit(client, files))
    claim_id = client.get("/api/claims").json()["items"][0]["id"]
    assert _decide(client, claim_id, "partial", 200).status_code == 201
    finish(client, submit(client, files))
    assert len(core.sent) == 1


def test_lost_decisions_are_sent_again(client, files, db, core):
    log_in(client)
    finish(client, submit(client, files))
    claim_id = client.get("/api/claims").json()["items"][0]["id"]
    _decide(client, claim_id, "partial", 200)
    with db() as connection:
        connection.execute("delete from jobs where kind = 'push_core'")
    assert core_link.requeue_unsent() == 1
    assert core_link.requeue_unsent() == 0
    pipeline.run_worker(30)
    assert len(core.sent) == 1


def test_password_guessing_is_stopped(client):
    guess = {"email": "officer@test", "password": "wrong"}
    codes = [client.post("/api/auth/login", json=guess).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_queue_can_show_the_oldest_claims_first(client, files):
    log_in(client)
    for claim in ("CLM1", "CLM2"):
        submit(client, files, claim)
    newest = [row["claim_ref"] for row in client.get("/api/claims").json()["items"]]
    oldest = [row["claim_ref"] for row in client.get("/api/claims?order=oldest").json()["items"]]
    assert newest == ["CLM2", "CLM1"] and oldest == ["CLM1", "CLM2"]


def test_hosted_worker_stays_for_a_quick_retry(client, files, monkeypatch):
    calls = []

    def fails_once(url):
        calls.append(url)
        if len(calls) == 1:
            raise ConnectionError("temporary")
        return url.encode()

    monkeypatch.setattr(pipeline, "download", fails_once)
    url = submit(client, files)
    pipeline.run_worker_with_retries(30)
    assert client.get(url).json()["status"] == "ready"


def test_hook_cannot_replace_a_decided_claim(client, files, db):
    log_in(client)
    url = submit(client, files)
    first = finish(client, url)
    with db() as connection:
        connection.execute("update claims set status = 'decided'")
    assert submit(client, files, bill={"total": "1.00"}) == url
    assert client.get(url).json() == first
    # Knowing only the claim number must not open the result.
    body = {"claim_id": "CLM1", "policy_number": "STH2409999", "files": ["https://files.test/a"]}
    assert client.post("/api/eval/claims", json=body).status_code == 409


def test_worker_key_is_not_the_session_secret(client, monkeypatch):
    secret = get_settings().app_secret.get_secret_value()

    def call(**headers):
        return client.post("/api/internal/work", headers=headers).status_code

    assert call() == 403
    assert call(**{"X-Worker-Key": secret}) == 403
    assert call(Authorization="Bearer ") == 403
    assert call(**{"X-Worker-Key": jobs.worker_key()}) == 200


def test_forged_address_does_not_reset_the_guess_limit(client):
    guess = {"email": "officer@test", "password": "wrong"}
    codes = [
        client.post(
            "/api/auth/login", json=guess, headers={"X-Forwarded-For": f"1.1.1.{n}"}
        ).status_code
        for n in range(11)
    ]
    assert codes[-1] == 429


@pytest.mark.parametrize("cookie", ["x", "x.y", "e30.\u00e9", "."])
def test_broken_session_is_refused(client, cookie):
    headers = {"Cookie": f"starr_session={cookie}".encode()}
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_unusual_characters_give_a_clear_error(client, files):
    log_in(client)
    assert client.get("/api/claims?search=%00").status_code == 422


def test_answers_are_not_cached_or_framed(client):
    headers = client.get("/api/health").headers
    assert headers["cache-control"] == "no-store"
    assert headers["x-frame-options"] == "DENY"
    assert headers["x-content-type-options"] == "nosniff"


def test_questions_leave_room_for_reading_claims(client, files, db, monkeypatch):
    log_in(client)
    submit(client, files)
    pipeline.run_worker(30)
    claim = client.get("/api/claims").json()["items"][0]["id"]
    with db() as connection:
        connection.execute(
            "insert into llm_calls (purpose, model, succeeded)"
            " select 'chat', 'test', true from generate_series(1, 6)"
        )
    reply = client.post(f"/api/claims/{claim}/chat", json={"question": "Who is the patient?"})
    assert reply.status_code == 429


def test_hook_cannot_open_or_replace_an_uploaded_claim(client, files, db):
    log_in(client)
    submit(client, files)
    with db() as connection:
        connection.execute("update claims set source = 'upload'")
    body = {"claim_id": "CLM1", "policy_number": "X", "files": ["https://files.test/a.pdf"]}
    assert client.post("/api/eval/claims", json=body).status_code == 409


def test_officer_cannot_reuse_a_claim_number(client, files):
    log_in(client)
    submit(client, files)
    path = f"uploads/{'a' * 32}/0"
    body = {
        "claim_ref": "CLM1",
        "policy_number": "STH2400001",
        "files": [{"name": "a", "path": path}],
    }
    assert client.post("/api/claims", json=body).status_code == 409


def test_long_file_continues_in_the_next_worker(client, files, db, monkeypatch):
    from PIL import Image

    url = submit(client, files)
    with db() as connection:
        connection.execute(
            "delete from jobs where kind <> 'read_document' or payload ->>"
            " 'document_id' <> (select id::text from documents where position = 1)"
        )
    monkeypatch.setattr(ocr, "load_pages", lambda _: [Image.new("RGB", (9, 9))] * 3)
    monkeypatch.setattr(ocr, "read_page", lambda image, **_: page(discharge_rows()))
    assert jobs.run_next(pipeline.HANDLERS, pipeline.after_job, stop_at=0)
    with db() as connection:
        job = connection.execute("select status, attempts from jobs").fetchone()
        assert connection.execute("select count(*) as n from pages").fetchone()["n"] == 1
    assert (job["status"], job["attempts"]) == ("queued", 0)
    pipeline.run_worker(30)
    with db() as connection:
        assert connection.execute("select count(*) as n from pages").fetchone()["n"] == 3
    assert client.get(url).json()["status"] == "ready"


def test_decisions_of_one_claim_are_sent_one_at_a_time(client, files, db):
    submit(client, files)
    with db() as connection:
        connection.execute("delete from jobs")
        claim = connection.execute("select id from claims").fetchone()["id"]
        jobs.enqueue(connection, "push_core", claim, decision_id="first")
        jobs.enqueue(connection, "push_core", claim, decision_id="second")
    assert jobs._take()["payload"]["decision_id"] == "first"
    assert jobs._take() is None


def test_claim_opens_when_page_images_are_not_available(client, files, monkeypatch):
    log_in(client)
    finish(client, submit(client, files))
    claim = client.get("/api/claims").json()["items"][0]["id"]

    def broken(self, paths):
        raise storage.StorageError("down")

    monkeypatch.setattr(storage.LocalStorage, "view_urls", broken)
    detail = client.get(f"/api/claims/{claim}").json()
    assert detail["adjudication"] and detail["pages"][0]["image_url"] is None


def test_worker_calls_that_arrive_together_do_not_pile_up(client, monkeypatch):
    from app.api import internal

    monkeypatch.setattr(internal, "_places", internal.threading.BoundedSemaphore(1))
    internal._places.acquire()
    headers = {"X-Worker-Key": jobs.worker_key()}
    assert client.post("/api/internal/work", headers=headers).json() == {"jobs": 0}


def submit_part(client, files, name, rows, claim="CLM1"):
    link = f"https://files.test/{claim}/{name}.pdf"
    files[link] = rows
    body = {"claim_id": claim, "policy_number": "STH2400001", "files": [link], "network": True}
    return client.post("/api/eval/claims", json=body).json()["status_url"]


def test_summary_without_a_bill_asks_for_the_bill(client, files):
    log_in(client)
    answer = finish(client, submit_part(client, files, "summary", discharge_rows()))["result"]
    assert (answer["decision"], answer["payable_amount"]) == ("query", 0)
    claim = client.get("/api/claims").json()["items"][0]["id"]
    result = client.get(f"/api/claims/{claim}").json()["adjudication"]["result"]
    assert result["reason"].startswith("No hospital bill was found")


def test_bill_without_a_summary_is_never_approved(client, files):
    url = submit_part(client, files, "bill", bill_rows(age="66 / F"))
    answer = finish(client, url)["result"]
    assert (answer["decision"], answer["payable_amount"]) == ("query", 12_000)


@pytest.mark.parametrize("is_sent_for_review", [False, True])
def test_missing_bill_can_be_added_later(client, files, monkeypatch, is_sent_for_review):
    log_in(client)
    url = submit_part(client, files, "summary", discharge_rows(age="66 years"))
    finish(client, url)
    claim = client.get("/api/claims").json()["items"][0]["id"]
    if is_sent_for_review:
        current = client.get(f"/api/claims/{claim}").json()["adjudication"]["id"]
        body = {"adjudication_id": current, "decision": "query", "payable_amount": 0}
        assert client.post(f"/api/claims/{claim}/decision", json=body).status_code == 201
    path = f"uploads/{'a' * 32}/0"
    files[path] = bill_rows(age="66 / F")
    saved = storage.get_storage()
    monkeypatch.setattr(type(saved), "load", lambda self, name: self_or_new(name, path))
    body = {"files": [{"name": "bill.pdf", "path": path}]}
    assert client.post(f"/api/claims/{claim}/files", json=body).status_code == 202
    answer = finish(client, url)["result"]
    assert (answer["decision"], answer["payable_amount"]) == ("partial", 12_000)


def self_or_new(name, path):
    return path.encode() if name == path else b"https://files.test/CLM1/summary.pdf"


def test_answer_arrives_in_parts(client, files, monkeypatch):
    log_in(client)
    finish(client, submit(client, files))
    claim = client.get("/api/claims").json()["items"][0]["id"]
    pieces = [
        '{"answer": "No. \\u20',
        'b912,000 \\"only',
        '\\"", "page_ids": ["x"], "cla',
        'uses": ["6.1"]}',
    ]
    monkeypatch.setattr(chat, "ask_stream", lambda *a, **k: iter(pieces))
    reply = client.post(f"/api/claims/{claim}/chat", json={"question": "Can I claim 35k?"})
    parts = [json.loads(line) for line in reply.text.splitlines()]
    assert "".join(part.get("text", "") for part in parts) == 'No. \u20b912,000 "only"'
    assert len(parts) == 4 and parts[-1] == {"page_ids": [], "clauses": ["6.1"]}


def test_busy_model_gives_a_clear_error(client, files, monkeypatch):
    log_in(client)
    finish(client, submit(client, files))
    claim = client.get("/api/claims").json()["items"][0]["id"]
    # The tests have no API key, so the model never answers.
    reply = client.post(f"/api/claims/{claim}/chat", json={"question": "Can I claim 35k?"})
    assert reply.status_code == 503


def test_restaurant_bill_is_never_approved(client, files):
    links = ["https://files.test/shop.jpg", "https://files.test/summary.pdf"]
    files[links[0]], files[links[1]] = shop_rows(), discharge_rows(age="66 years")
    body = {"claim_id": "CLM1", "policy_number": "STH2400001", "files": links, "network": True}
    answer = finish(client, client.post("/api/eval/claims", json=body).json()["status_url"])
    assert answer["result"]["decision"] == "query"
    assert answer["result"]["fraud_flags"] == []


def test_queue_is_split_into_pages(client, files):
    log_in(client)
    for number in range(1, 6):
        url = submit(client, files, f"CLM{number}", bill={"number": f"APO/2026/{number}"})
        finish(client, url)
    pages = [client.get(f"/api/claims?size=2&page={n}").json() for n in (1, 2, 3, 4)]
    shown = [[row["claim_ref"] for row in found["items"]] for found in pages]
    assert shown == [["CLM5", "CLM4"], ["CLM3", "CLM2"], ["CLM1"], []]
    # Bills with the same amounts are flagged, except in the first claim.
    counts = {"all": 5, "ready": 5, "flagged": 4, "reading": 0, "failed": 0}
    assert all(found["total"] == 5 and found["counts"] == counts for found in pages)
    flagged = client.get("/api/claims?group=flagged&size=1").json()
    assert flagged["total"] == 4 and len(flagged["items"]) == 1
    assert client.get("/api/claims?page=0").status_code == 422


def test_next_claim_starts_again_at_the_end(client, files):
    log_in(client)
    for claim in ("CLM1", "CLM2", "CLM3"):
        finish(client, submit(client, files, claim))
    rows = client.get("/api/claims?order=oldest").json()["items"]
    first, second, third = (row["id"] for row in rows)
    order = [client.get(f"/api/claims/{claim}/next").json()["id"] for claim in (first, third)]
    assert order == [second, first]


def test_audit_log_is_split_into_pages(client, files):
    finish(client, submit(client, files))
    log_in(client)
    first, second = (client.get(f"/api/audit?size=2&page={n}").json() for n in (1, 2))
    assert first["total"] > 2 and first["total"] == second["total"]
    assert first["items"][-1]["id"] > second["items"][0]["id"]
