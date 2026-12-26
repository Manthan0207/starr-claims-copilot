"""SOAP 1.1 client for the Starr core system."""

import logging
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Protocol
from xml.sax.saxutils import escape

import httpx
from lxml import etree

from app.rules.models import Plan, Policy

logger = logging.getLogger(__name__)

NAMESPACE = "http://starrhealth.example/core/v1"
MAX_ATTEMPTS = 5
MAX_LOGINS = 3
# Characters that XML 1.0 does not allow.
_NOT_XML = re.compile(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


class CoreError(Exception):
    """The core system refused the request."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


class CoreUnavailableError(CoreError):
    """The core system did not answer after all retries."""


class PolicyNotFoundError(CoreError):
    """No policy exists with this number."""


class SessionStore(Protocol):
    def take(self) -> str | None:
        """Return a live token and count one call against it."""

    def save(self, token: str) -> None: ...

    def discard(self, token: str) -> None: ...


class MemorySessionStore:
    """Session store for tests and single-process tools."""

    def __init__(self, max_calls: int = 24, max_seconds: int = 270, clock=time.monotonic):
        self._max_calls, self._max_seconds, self._clock = max_calls, max_seconds, clock
        self._token: str | None = None
        self._calls, self._started = 0, 0.0

    def take(self) -> str | None:
        expired = self._clock() - self._started >= self._max_seconds
        if self._token is None or expired or self._calls >= self._max_calls:
            return None
        self._calls += 1
        return self._token

    def save(self, token: str) -> None:
        self._token, self._calls, self._started = token, 0, self._clock()

    def discard(self, token: str) -> None:
        if self._token == token:
            self._token = None


@dataclass(frozen=True)
class Submission:
    reference_number: str
    status: str


@dataclass(frozen=True)
class CoreStatus:
    status: str
    reference_number: str
    payable_amount: str


class CoreClient:
    def __init__(
        self,
        url: str,
        username: str,
        password: str,
        sessions: SessionStore,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._url = url.rstrip("/") + "/core"
        self._username, self._password = username, password
        self._sessions = sessions
        self._http = http or httpx.Client(timeout=httpx.Timeout(20.0, connect=8.0))
        self._sleep = sleep

    def get_policy(self, policy_number: str) -> Policy:
        data = self._call("GetPolicy", {"PolicyNumber": policy_number})
        return Policy(
            policy_number=data["PolicyNumber"],
            plan=Plan(data["Plan"].strip().upper()),
            member_name=data["MemberName"],
            age=int(data["Age"]),
            gender=data["Gender"],
            date_of_birth=date.fromisoformat(data["DateOfBirth"]),
            sum_insured=int(float(data["SumInsured"])),
            first_policy_start=date.fromisoformat(data["FirstPolicyStartDate"]),
        )

    def submit_decision(
        self, claim_id: str, decision: str, payable_amount: int, remarks: str, request_id: str
    ) -> Submission:
        """Safe to repeat: the core returns the first result for the same request id."""
        data = self._call(
            "SubmitClaimDecision",
            {
                "ClaimId": claim_id,
                "Decision": decision.upper(),
                "PayableAmount": str(payable_amount),
                "Remarks": remarks[:500],
                "RequestId": request_id,
            },
        )
        return Submission(data.get("ReferenceNumber", ""), data.get("Status", ""))

    def get_claim_status(self, claim_id: str) -> CoreStatus:
        data = self._call("GetClaimStatus", {"ClaimId": claim_id})
        return CoreStatus(
            data.get("Status", ""), data.get("ReferenceNumber", ""), data.get("PayableAmount", "")
        )

    def _login(self) -> str:
        data = self._send("Login", {"Username": self._username, "Password": self._password})
        self._sessions.save(data["SessionToken"])
        return self._sessions.take() or data["SessionToken"]

    def _call(self, operation: str, values: dict[str, str]) -> dict[str, str]:
        for _ in range(MAX_LOGINS):
            token = self._sessions.take() or self._login()
            try:
                return self._send(operation, {"SessionToken": token, **values})
            except CoreError as error:
                if error.code != "SESSION_EXPIRED":
                    raise
                self._sessions.discard(token)
        raise CoreUnavailableError("SESSION_EXPIRED", "Session kept expiring after new logins")

    def _send(self, operation: str, values: dict[str, str]) -> dict[str, str]:
        """Send one request, retrying when the core is busy or unreachable."""
        problem = "no response"
        for attempt in range(MAX_ATTEMPTS):
            if attempt:
                self._sleep(min(2 ** (attempt - 1), 8) + random.uniform(0, 0.5))
            try:
                response = self._http.post(
                    self._url,
                    content=_envelope(operation, values),
                    headers={
                        "Content-Type": "text/xml; charset=utf-8",
                        "SOAPAction": operation,
                    },
                )
                return _parse(response.content)
            except httpx.HTTPError as error:
                problem = type(error).__name__
            except etree.XMLSyntaxError:
                problem = "invalid XML"
            except CoreError as error:
                if error.code != "SYSTEM_BUSY":
                    raise
                problem = error.code
            logger.warning("Core %s attempt %d failed: %s", operation, attempt + 1, problem)
        raise CoreUnavailableError("CORE_UNAVAILABLE", f"{operation} failed: {problem}")


def _envelope(operation: str, values: dict[str, str]) -> bytes:
    body = "".join(
        f"<{name}>{escape(_NOT_XML.sub(' ', value))}</{name}>" for name, value in values.items()
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
        f'<{operation} xmlns="{NAMESPACE}">{body}</{operation}>'
        "</soap:Body></soap:Envelope>"
    ).encode()


def _parse(content: bytes) -> dict[str, str]:
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    values = {
        etree.QName(node).localname: (node.text or "").strip()
        for node in etree.fromstring(content, parser).iter(etree.Element)
        if len(node) == 0
    }
    if "faultstring" in values or "ErrorCode" in values:
        code, message = values.get("ErrorCode", "SOAP_FAULT"), values.get("faultstring", "")
        if code == "POLICY_NOT_FOUND":
            raise PolicyNotFoundError(code, message)
        raise CoreError(code, message)
    return values
