"""Bounded synchronous HTTPS reads shared by the railway and weather clients.

Socket timeouts bound inactivity. DNS, TLS and individual http.client calls
(including header parsing) cannot be preempted by a Python deadline check.
"""

import http.client
import json
import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from .execution import Execution


def decode_json(body: bytes) -> dict:
    """Reject repeated fields and non-finite provider values before cache admission."""

    def unique(pairs: list[tuple[str, object]]) -> dict:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError
        return result

    def finite(token: str) -> float:
        value = float(token)
        if not math.isfinite(value):
            raise ValueError
        return value

    return json.loads(body, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)


@contextmanager
def get(
    host: str,
    path: str,
    headers: dict[str, str],
    execution: Execution | None,
    start: Callable[[], None],
) -> Iterator[tuple[http.client.HTTPResponse, Callable[[int], bytes]]]:
    """Re-clamp before sending, waiting for headers and reading each bounded chunk."""
    conn = http.client.HTTPSConnection(host, timeout=execution.timeout() if execution else 8)
    try:
        # Constructing the connection may initialize a TLS context before any I/O.
        if execution:
            conn.timeout = execution.timeout()
        start()
        conn.connect()
        # getresponse can detach a closing connection from the HTTPConnection.
        sock = conn.sock

        def clamp() -> None:
            if execution:
                timeout = execution.timeout()
                if sock is not None:
                    sock.settimeout(timeout)

        clamp()
        conn.request("GET", path, headers=headers)
        clamp()
        with conn.getresponse() as response:

            def read(size: int) -> bytes:
                # A length-delimited final chunk may have closed the detached socket.
                if isinstance(response, http.client.HTTPResponse) and response.isclosed():
                    return b""
                clamp()
                # read1 avoids waiting to fill a whole chunk on a slow stream.
                if hasattr(type(response), "read1"):
                    chunk = response.read1(size)
                else:
                    chunk = response.read(size)
                if execution:
                    execution.timeout()
                return chunk

            yield response, read
    finally:
        conn.close()
