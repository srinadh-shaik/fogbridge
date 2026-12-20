"""Offline Cognito and API Gateway contract tests, no deployed endpoint required."""

import base64
import hashlib
import json
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from botocore.credentials import Credentials
from cryptography.hazmat.primitives.asymmetric import rsa

from backend.application.simulation import SCENARIOS
from infra.demo import oidc, server, signing

REGION = "ap-south-1"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True) | {
    "kid": "test",
    "use": "sig",
}
LOGIN = oidc.Login("dtest.cloudfront.net", REGION, REGION + "_test", "example", "democlient")
HEALTH = {"status": "ok", "service": "fogbridge", "api_version": "v1"}


def _token(**extra):
    now = int(time.time())
    claims = {
        "sub": "pax_anon_test",
        "cognito:groups": ["fogbridge-judges"],
        "iss": LOGIN.issuer,
        "nonce": "test",
        "aud": LOGIN.client_id,
        "token_use": "id",
        "iat": now - 2,
        "exp": now + 1100,
    } | extra
    return jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "test"})


def _site(root=Path("/nonexistent")):
    login = oidc.Login(LOGIN.site, REGION, LOGIN.pool, LOGIN.prefix, LOGIN.client_id)
    login.keys = {"test": KEY.public_key()}
    login.renew = time.monotonic() + 300
    return server.Site(
        login,
        signing.Gateway("example123", REGION, Credentials("mock", "testing", "session-test")),
        root,
    )


def _event(path="/api/health", body=None, token=None):
    return {
        "requestContext": {"http": {"method": "GET" if body is None else "POST"}},
        "rawPath": path,
        "rawQueryString": "",
        "cookies": [oidc.SESSION + "=" + (token if token is not None else _token())],
        "headers": {
            "origin": LOGIN.origin,
            "sec-fetch-site": "same-origin",
            "content-type": "application/json",
            "x-amz-content-sha256": hashlib.sha256((body or "").encode()).hexdigest(),
            "authorization": "untrusted",
            "x-forwarded-user": "untrusted",
        },
        "body": body,
    }


def test_oidc_roundtrip_and_logout(tmp_path):
    """Exercise state, challenge, nonce, discovery key, signed cookie and authentication."""
    (tmp_path / "index.html").write_text("passenger")
    site = _site(tmp_path)
    site.login.renew = 0
    first = site.serve(_event("/", token=""))
    assert first["statusCode"] == 303
    query = parse_qs(urlsplit(first["headers"]["Location"]).query)
    assert query["redirect_uri"] == [LOGIN.callback] and query["code_challenge_method"] == ["S256"]
    flow = first["cookies"][1].split(";")[0]
    verifier = flow.split(".")[-1]
    assert query["code_challenge"] == [
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    ]
    event = _event("/oauth2/callback") | {
        "cookies": [flow],
        "rawQueryString": "code=example&state=" + query["state"][0],
    }
    with patch.object(httpx, "post") as redeem, patch.object(httpx, "get") as jwks:
        assert site.serve(event | {"rawQueryString": "code=a&state=invalid"})["statusCode"] == 403
        redeem.assert_not_called()
        jwks.return_value = httpx.Response(
            200, request=httpx.Request("GET", LOGIN.issuer), json={"keys": [JWK]}
        )
        redeem.return_value = httpx.Response(200, json={"id_token": _token()})
        assert site.serve(event)["statusCode"] == 403
        redeem.return_value = httpx.Response(
            200, json={"id_token": _token(nonce=query["nonce"][0])}
        )
        done = site.serve(event)
        assert redeem.call_args.kwargs["data"]["code_verifier"] == verifier
        assert jwks.call_args.args[0] == LOGIN.issuer + "/.well-known/jwks.json"
    assert done["statusCode"] == 303 and done["headers"]["Location"] == "/"
    cookie = done["cookies"][1]
    assert "Secure; HttpOnly; SameSite=Lax" in cookie and "Domain=" not in cookie
    page = site.serve(_event("/") | {"cookies": [cookie.split(";")[0]]})
    assert base64.b64decode(page["body"]) == b"passenger"
    logout = site.serve(_event("/logout"))
    assert logout["headers"]["Location"] == LOGIN.logout() and "Max-Age=0" in logout["cookies"][0]


@pytest.mark.parametrize(
    "token,status",
    [
        ("", 401),
        ("bad", 401),
        (_token(exp=int(time.time()) - 60), 401),
        (_token(aud="other"), 401),
        (_token(iss="other"), 401),
        (_token(token_use="access"), 401),
        (_token(**{"cognito:groups": []}), 403),
        (_token()[:-10] + "abcdef", 401),
    ],
)
def test_sessions(token, status):
    """No cookie, tampering, other pools and expiry all deny invocation."""
    assert _site().serve(_event(token=token))["statusCode"] == status


@pytest.mark.parametrize(
    "path",
    [
        "/api/other",
        "/api/v1/assessments",
        "/health",
        "/research/history",
        "/assets/../index.html",
        "/fog-stations.json",
        "/api/%68ealth",
        "//example.invalid",
    ],
)
def test_restricted_routes(path):
    """No generic proxy, alternate methods, or research paths."""
    assert _site().serve(_event(path))["statusCode"] == 404


@pytest.mark.parametrize(
    "body,expected",
    [
        ('{"mode":"live","scenario":"tight"}', 400),
        ('{"mode":"simulation","scenario":"unknown"}', 422),
        ('{"mode":"simulation","scenario":"tight","url":"other"}', 400),
        ('{"mode":"simulation","scenario":"tight","scenario":"comfortable"}', 400),
        ("[" * 2000, 400),
        ("x" * 8193, 413),
        ("null", 400),
    ],
)
def test_malformed(body, expected):
    """Validate the entire object before any upstream call."""
    assert _site().serve(_event("/api/v1/assessments", body))["statusCode"] == expected


def test_origin_and_destination():
    """Prevent query injection, origin spoofing and payload substitution."""
    event = _event("/api/v1/assessments", '{"mode":"simulation","scenario":"tight"}')
    for key, value, status in [
        ("origin", "", 403),
        ("origin", "https://other.invalid", 403),
        ("sec-fetch-site", "cross-site", 403),
        ("x-amz-content-sha256", "tampered", 400),
        ("content-encoding", "gzip", 415),
    ]:
        assert (
            _site().serve(event | {"headers": event["headers"] | {key: value}})["statusCode"]
            == status
        )
    assert _site().serve(event | {"rawQueryString": "url=elsewhere"})["statusCode"] == 400
    with pytest.raises(ValueError):
        signing.Gateway("example123.other", REGION, _site().api.credentials)


@pytest.mark.parametrize("scenario", [*SCENARIOS, None])
def test_sigv4(scenario):
    """Exercise the actual SigV4 implementation using ephemeral offline credentials."""
    assert set(SCENARIOS) == signing.SCENARIOS and len(SCENARIOS) == 16
    doc = {"scenario": scenario, "mode": "simulation"}
    event = _event("/api/v1/assessments", json.dumps(doc)) if scenario else _event()

    def transport(req):
        assert (
            str(req.url)
            == "https://example123.execute-api.ap-south-1.amazonaws.com" + event["rawPath"][4:]
        )
        assert req.method == event["requestContext"]["http"]["method"]
        assert "/ap-south-1/execute-api/aws4_request" in req.headers["authorization"]
        assert req.headers["x-amz-security-token"] == "session-test"
        assert "cookie" not in req.headers and "x-forwarded-user" not in req.headers
        assert req.content == (
            json.dumps({"mode": "simulation", "scenario": scenario}, separators=(",", ":")).encode()
            if scenario
            else b""
        )
        return httpx.Response(
            200,
            json=doc | {"api_version": "v1"} if scenario else HEALTH,
            headers={"Set-Cookie": "untrusted"},
        )

    with patch.object(
        httpx,
        "AsyncClient",
        return_value=httpx.AsyncClient(transport=httpx.MockTransport(transport)),
    ):
        result = _site().serve(event)
    assert (
        result["statusCode"] == 200 and not result["cookies"] and "session-test" not in str(result)
    )


@pytest.mark.parametrize(
    "status,expected", [(302, 502), (429, 429), (503, 503), (403, 403), (0, 504), (200, 502)]
)
def test_gateway_failures(status, expected):
    """Keep safe errors and discard raw diagnostics, oversized bodies and redirects."""

    def reply(req):
        if not status:
            raise httpx.ReadTimeout("offline")
        if status == 200:
            return httpx.Response(200, content=b"x" * 131073)
        return httpx.Response(
            status,
            headers={"Retry-After": "2", "Location": "https://other.invalid"},
            json={
                "message": "private",
                "error": {
                    "code": "RATE_LIMITED",
                    "request_id": "abc",
                    "message": "Wait",
                    "debug": "private",
                },
            },
        )

    with patch.object(
        httpx, "AsyncClient", return_value=httpx.AsyncClient(transport=httpx.MockTransport(reply))
    ):
        result = _site().serve(_event())
    assert result["statusCode"] == expected and "private" not in str(result)
    if status == 429:
        assert "Wait" in result["body"] and result["headers"]["Retry-After"] == "2"


def test_limit_and_expiry():
    """Bound bursts and per-judge traffic without retaining tokens."""
    limit = server._Traffic()
    with patch.object(time, "monotonic", side_effect=[0, 0, 0, 2, 2, 4, 4, 6, 12]):
        assert [limit.accept("opaque") for _ in range(9)] == [
            True,
            True,
            False,
            True,
            True,
            True,
            True,
            False,
            True,
        ]
