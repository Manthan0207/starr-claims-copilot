"""Core adapter tests against a fake SOAP server."""

import re

import httpx
import pytest
from lxml import etree

from app.core.soap import (
    CoreClient,
    CoreUnavailableError,
    MemorySessionStore,
    PolicyNotFoundError,
    _envelope,
)

POLICY_XML = (
    "<PolicyNumber>STH1</PolicyNumber><Plan>SENIOR</Plan><MemberName>Asha Rao</MemberName>"
    "<Age>66</Age><Gender>F</Gender><DateOfBirth>1960-02-01</DateOfBirth>"
    "<SumInsured>500000</SumInsured><FirstPolicyStartDate>2020-01-01</FirstPolicyStartDate>"
)


class FakeCore:
    """Mimics session limits, faults and idempotent submissions."""

    def __init__(self, faults=(), calls_per_session=25):
        self.faults = list(faults)
        self.calls_per_session = calls_per_session
        self.logins = 0
        self.sessions: dict[str, int] = {}
        self.submissions: dict[str, str] = {}
        self.operations: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        operation = request.headers["SOAPAction"]
        body = request.content.decode()
        self.operations.append(operation)
        fault = self.faults.pop(0) if self.faults else None
        if fault == "TIMEOUT_AFTER_WRITE":
            self._handle(operation, body)
            raise httpx.ReadTimeout("slow")
        if fault == "TIMEOUT":
            raise httpx.ReadTimeout("slow")
        if fault == "HTML":
            return httpx.Response(502, text="<html><body>Bad gateway")
        if fault:
            return self._fault(fault)
        return self._handle(operation, body)

    def _handle(self, operation, body):
        if operation == "Login":
            self.logins += 1
            token = f"T{self.logins}"
            self.sessions[token] = 0
            return self._reply(f"<SessionToken>{token}</SessionToken>")
        token = re.search(r"<SessionToken>(.*?)</SessionToken>", body)[1]
        if self.sessions.get(token, 99) >= self.calls_per_session:
            return self._fault("SESSION_EXPIRED")
        self.sessions[token] += 1
        if operation == "GetPolicy":
            return self._reply(POLICY_XML)
        if operation == "SubmitClaimDecision":
            request_id = re.search(r"<RequestId>(.*?)</RequestId>", body)[1]
            reference = self.submissions.setdefault(request_id, f"R{len(self.submissions) + 1}")
            return self._reply(
                f"<ReferenceNumber>{reference}</ReferenceNumber><Status>ACCEPTED</Status>"
            )
        return self._reply("<Status>ACCEPTED</Status><ReferenceNumber>R1</ReferenceNumber>")

    @staticmethod
    def _reply(inner):
        return httpx.Response(200, text=f"<Envelope><Body>{inner}</Body></Envelope>")

    @staticmethod
    def _fault(code):
        return httpx.Response(
            500,
            text=f"<Envelope><Fault><faultstring>{code}</faultstring>"
            f"<detail><ErrorCode>{code}</ErrorCode></detail></Fault></Envelope>",
        )


def make_client(core, store=None):
    http = httpx.Client(transport=httpx.MockTransport(core))
    store = store or MemorySessionStore()
    return CoreClient("https://core.test", "u", "p", store, http, sleep=lambda _: None)


def test_policy_is_read_and_session_is_reused():
    core = FakeCore()
    client = make_client(core)
    assert client.get_policy("STH1").member_name == "Asha Rao"
    client.get_policy("STH1")
    assert core.logins == 1


def test_expired_session_logs_in_again():
    core = FakeCore(calls_per_session=2)
    client = make_client(core)
    for _ in range(5):
        client.get_policy("STH1")
    assert core.logins == 3


def test_session_is_replaced_before_the_call_limit():
    core = FakeCore()
    client = make_client(core)
    for _ in range(30):
        client.get_policy("STH1")
    assert core.logins == 2
    assert core.operations.count("GetPolicy") == 30


def test_session_is_replaced_before_the_time_limit():
    now = [0.0]
    core = FakeCore()
    client = make_client(core, MemorySessionStore(clock=lambda: now[0]))
    client.get_policy("STH1")
    now[0] = 280.0
    client.get_policy("STH1")
    assert core.logins == 2


@pytest.mark.parametrize("fault", ["SYSTEM_BUSY", "TIMEOUT", "HTML"])
def test_temporary_faults_are_retried(fault):
    core = FakeCore(faults=[fault, fault])
    assert make_client(core).get_policy("STH1").age == 66


def test_gives_up_after_the_last_attempt():
    with pytest.raises(CoreUnavailableError):
        make_client(FakeCore(faults=["SYSTEM_BUSY"] * 5)).get_policy("STH1")


def test_unknown_policy_is_not_retried():
    core = FakeCore(faults=[None, "POLICY_NOT_FOUND"])
    with pytest.raises(PolicyNotFoundError):
        make_client(core).get_policy("STH404")
    assert core.operations == ["Login", "GetPolicy"]


def test_a_lost_reply_does_not_submit_twice():
    core = FakeCore(faults=[None, "TIMEOUT_AFTER_WRITE"])
    result = make_client(core).submit_decision("CLM1", "approve", 100, "ok & done", "REQ-1")
    assert result.reference_number == "R1"
    assert core.submissions == {"REQ-1": "R1"}
    assert core.operations.count("SubmitClaimDecision") == 2


def test_remarks_with_odd_characters_stay_valid_xml():
    content = _envelope("SubmitClaimDecision", {"Remarks": "a\x00b\x0b <c> & ₹"})
    assert etree.fromstring(content).findtext(".//{*}Remarks") == "a b  <c> & ₹"
