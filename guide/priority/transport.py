"""HTTP transport between the three independent guide desks.

Every desk keeps its own durable database. The only channel to a peer is the
loopback relay whose base address is provided through the process environment.
"""
import json
import os
from contextlib import closing
from http.client import HTTPConnection
from urllib.parse import urlsplit

from guide.contracts import GuideError


class PeerUnavailable(GuideError):
    def __init__(self, desk: str):
        super().__init__(503, 'peer_unreachable', desk=desk)
        self.desk = desk


def local_desk() -> str | None:
    return os.environ.get('POINTWISE_GUIDE_DESK') or None


def _peers() -> dict:
    raw = os.environ.get('POINTWISE_GUIDE_PEERS')
    if not raw:
        return {}
    try:
        peers = json.loads(raw)
    except ValueError as error:
        raise GuideError(503, 'peer_configuration_invalid') from error
    return peers if isinstance(peers, dict) else {}


def peer_base(desk: str) -> str | None:
    base = _peers().get(desk)
    return base if isinstance(base, str) else None


class PeerResponse:
    def __init__(self, status: int, payload: dict):
        self.status = status
        self.payload = payload


def call_peer(desk: str, method: str, path: str, body: dict | None = None, *,
              timeout: float = 5.0) -> PeerResponse:
    """Call another desk through its configured relay base address."""
    base = peer_base(desk)
    if base is None:
        raise PeerUnavailable(desk)
    parts = urlsplit(base)
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
    headers = {'Content-Type': 'application/json'} if body is not None else {}
    try:
        with closing(HTTPConnection(parts.hostname, parts.port, timeout=timeout)) as connection:
            connection.request(method, parts.path.rstrip('/') + path, data, headers)
            with connection.getresponse() as response:
                status = response.status
                raw = response.read()
                payload = json.loads(raw.decode('utf-8')) if raw else {}
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise PeerUnavailable(desk) from error
    if not isinstance(payload, dict):
        raise PeerUnavailable(desk)
    # 503 is the relay's transport-level signal that a directed link is down.
    if status == 503:
        raise PeerUnavailable(desk)
    return PeerResponse(status, payload)
