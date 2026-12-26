"""Downloads claim files and refuses links to private networks."""

import ipaddress
import socket
import time
from urllib.parse import urljoin, urlsplit

import httpx

from app.services.jobs import PermanentError

MAX_BYTES = 25 * 1024 * 1024
MAX_REDIRECTS = 3
MAX_SECONDS = 90


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _is_public(text: str) -> bool:
    address = ipaddress.ip_address(text)
    if address.version == 6 and address in _NAT64:
        # These addresses carry an IPv4 address in their last 32 bits.
        address = ipaddress.ip_address(int(address) & 0xFFFFFFFF)
    return address.is_global


def check_public_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise PermanentError("File link must be an http or https address")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        found = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise ConnectionError("File host could not be found") from error
    for entry in found:
        if not _is_public(entry[4][0]):
            raise PermanentError("File link points to a private address")


def _check_peer(response: httpx.Response) -> None:
    """Check the address we really connected to, in case the host name changed its answer."""
    stream = response.extensions.get("network_stream")
    peer = stream.get_extra_info("server_addr") if stream else None
    if peer and not _is_public(peer[0]):
        raise PermanentError("File link points to a private address")


def download(url: str) -> bytes:
    deadline = time.monotonic() + MAX_SECONDS
    with httpx.Client(timeout=30, follow_redirects=False) as http:
        for _ in range(MAX_REDIRECTS + 1):
            check_public_url(url)
            with http.stream("GET", url) as response:
                _check_peer(response)
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                if response.status_code in (400, 401, 403, 404, 410):
                    raise PermanentError(f"File link returned {response.status_code}")
                response.raise_for_status()
                content = bytearray()
                for chunk in response.iter_bytes():
                    content += chunk
                    if len(content) > MAX_BYTES:
                        raise PermanentError("File is larger than 25 MB")
                    if time.monotonic() > deadline:
                        raise TimeoutError("File host is too slow")
                return bytes(content)
    raise PermanentError("File link redirects too many times")
