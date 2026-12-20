"""Authenticated CloudFront origin. Lambda URL uses IAM and payload format 2.0."""

import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import re
import time
from collections import deque
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl

import httpx
import jwt
from botocore.exceptions import BotoCoreError
from botocore.session import Session

from .oidc import FLOW, SESSION, Login, cookie
from .signing import SCENARIOS, Gateway

_ROUTES = {("GET", "/api/health"), ("POST", "/api/v1/assessments")}
_ASSET = re.compile(r"/assets/[A-Za-z0-9_-]+-[A-Za-z0-9_-]{8,}\.(js|css|woff2)")
_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
}


def _unique(items: list[tuple]) -> dict:
    data = dict(items)
    if len(data) != len(items):
        raise ValueError
    return data


class _Traffic:
    """Per warm Lambda environment, one bounded 10-second window, at most two calls per second."""

    def __init__(self) -> None:
        self.recent: deque[tuple[float, bytes]] = deque()

    def accept(self, cookie: str) -> bool:
        now = time.monotonic()
        while self.recent and self.recent[0][0] <= now - 10:
            self.recent.popleft()
        key = hashlib.sha256(cookie.encode()).digest()
        if len(self.recent) >= 10 or sum(k == key for _, k in self.recent) >= 6:
            return False
        if len(self.recent) >= 2 and self.recent[-2][0] > now - 1:
            return False
        self.recent.append((now, key))
        return True


def _response(
    status: int, body: str = "", media: str = "text/plain", *, cookies: tuple = (), **headers: str
) -> dict:
    return {
        "statusCode": status,
        "body": body,
        "cookies": list(cookies),
        "headers": _HEADERS | {"Content-Type": media} | headers,
    }


def _redirect(url: str, *cookies: str) -> dict:
    return _response(303, cookies=cookies, Location=url)


def _cookies(event: dict) -> dict:
    pairs = []
    for line in event.get("cookies") or []:
        for part in line.split(";"):
            k, _, v = part.strip().partition("=")
            if k in (SESSION, FLOW):
                pairs.append((k, v))
    return _unique(pairs)


async def _call(api: Gateway, scenario: str | None) -> dict:
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        status, data, retry = await api.call(client, scenario)
    return _response(
        status,
        json.dumps(data, allow_nan=False),
        "application/json",
        **({"Retry-After": retry} if retry else {}),
    )


class Site:
    """Authenticate before serving either passenger files or the two API routes."""

    def __init__(self, login: Login, api: Gateway, static: Path):
        self.login = login
        self.api = api
        self.static = static
        self.traffic = _Traffic()

    def serve(self, event: dict) -> dict:
        """Translate a v2 event without proxying any caller-controlled destination or headers."""
        method = event["requestContext"]["http"]["method"]
        path = event["rawPath"]
        headers = {k.lower(): v for k, v in event["headers"].items()}
        raw = event.get("rawQueryString", "")
        if method == "GET" and event.get("body"):
            return _response(400)
        jar = _cookies(event)
        if (method, path) == ("GET", "/oauth2/callback"):
            try:
                query = _unique(parse_qsl(raw, strict_parsing=True, max_num_fields=5))
                token = self.login.finish(
                    jar.get(FLOW, ""), query.get("state", ""), query.get("code", "")
                )
                return _redirect("/", cookie(FLOW), token)
            except (jwt.InvalidTokenError, ValueError, PermissionError, TypeError):
                return _response(403, "Sign-in denied.", cookies=(cookie(FLOW), cookie(SESSION)))
        if raw:
            return _response(400)
        if (method, path) == ("GET", "/signed-out"):
            return _response(200, "Signed out.")
        api = (method, path) in _ROUTES
        if not api and (
            method != "GET"
            or not (path in ("/", "/index.html", "/logout") or _ASSET.fullmatch(path))
        ):
            return _response(404)
        if (api or path == "/logout") and (
            headers.get("origin", "" if method == "POST" else self.login.origin)
            != self.login.origin
            or headers.get("sec-fetch-site", "" if path == "/logout" else "same-origin")
            != "same-origin"
        ):
            return _response(403)
        if path == "/logout":
            return _redirect(self.login.logout(), cookie(SESSION), cookie(FLOW))
        token = jar.get(SESSION, "")
        try:
            claims = self.login.verify(token)
        except PermissionError:
            return _response(403, "Judge access required.", cookies=(cookie(SESSION),))
        except (jwt.InvalidTokenError, ValueError, TypeError):
            if path in ("/", "/index.html"):
                location, state = self.login.start()
                return _redirect(location, cookie(SESSION), state)
            return _response(401, "Sign in again.", cookies=(cookie(SESSION),))
        if not api:
            file = self.static / ("index.html" if path in ("/", "/index.html") else path[1:])
            if not file.is_file() or file.resolve() != file:
                return _response(404)
            media = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            result = _response(200, base64.b64encode(file.read_bytes()).decode(), media)
            result["isBase64Encoded"] = True
            return result
        scenario = None
        if method == "POST":
            if "content-encoding" in headers or not re.fullmatch(
                r"application/json(?:;\s*charset=utf-8)?", headers.get("content-type", "").lower()
            ):
                return _response(415)
            body = event.get("body") or ""
            if len(body) > 10924:
                return _response(413)
            try:
                payload = (
                    base64.b64decode(body, validate=True)
                    if event.get("isBase64Encoded")
                    else body.encode()
                )
                if len(payload) > 8192:
                    return _response(413)
                if headers.get("x-amz-content-sha256") != hashlib.sha256(payload).hexdigest():
                    return _response(400)
                obj = json.loads(payload.decode(), object_pairs_hook=_unique)
                if (
                    not isinstance(obj, dict)
                    or set(obj) != {"mode", "scenario"}
                    or obj["mode"] != "simulation"
                ):
                    return _response(400)
                scenario = obj["scenario"]
                if not isinstance(scenario, str) or scenario not in SCENARIOS:
                    return _response(422)
            except (ValueError, RecursionError):
                return _response(400)
        if not self.traffic.accept(claims["sub"]):
            return _response(429, **{"Retry-After": "10"})
        try:
            return asyncio.run(_call(self.api, scenario))
        except (TimeoutError, httpx.TimeoutException):
            return _response(504)
        except (ValueError, BotoCoreError, httpx.HTTPError, RecursionError):
            return _response(502)


@lru_cache(maxsize=1)
def _site() -> Site:
    region = os.environ["AWS_REGION"]
    login = Login(
        os.environ["SITE_DOMAIN"],
        region,
        os.environ["POOL"],
        os.environ["PREFIX"],
        os.environ["CLIENT"],
    )
    return Site(
        login,
        Gateway(os.environ["API_ID"], region, Session().get_credentials()),
        Path(__file__).parent / "passenger",
    )


def handler(event: dict, context: object) -> dict:
    """Fail closed during bootstrap and keep authentication diagnostics out of responses."""
    if not os.environ.get("SITE_DOMAIN"):
        return _response(503)
    try:
        return _site().serve(event)
    except (ValueError, KeyError, TypeError, RecursionError):
        return _response(400)
    except (BotoCoreError, httpx.HTTPError, jwt.PyJWTError):
        return _response(503)
