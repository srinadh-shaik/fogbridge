"""Cognito authorization code flow. Only the verified ID token becomes a session."""

import base64
import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx
import jwt

SESSION = "__Host-fogbridge"
FLOW = "__Host-fogbridge-flow"


def cookie(name: str, value: str = "", ttl: int = 0) -> str:
    """Set or expire a host-only, HTTPS-only cookie."""
    return f"{name}={value}; Path=/; Max-Age={ttl}; Secure; HttpOnly; SameSite=Lax"


@dataclass
class Login:
    """Trust a single Cognito issuer, app client and generated CloudFront domain."""

    site: str
    region: str
    pool: str
    prefix: str
    client_id: str
    keys: dict = field(default_factory=dict, init=False)
    renew: float = field(default=0, init=False)

    def __post_init__(self) -> None:
        if not (
            re.fullmatch(r"d[a-z0-9]+\.cloudfront\.net", self.site)
            and re.fullmatch(r"[a-z]{2}-[a-z]+-[0-9]", self.region)
            and re.fullmatch(re.escape(self.region) + r"_[a-zA-Z0-9]+", self.pool)
            and re.fullmatch("[a-z0-9-]{1,63}", self.prefix)
            and re.fullmatch("[a-z0-9]+", self.client_id)
        ):
            raise ValueError("Invalid login configuration")
        self.origin = "https://" + self.site
        self.issuer = f"https://cognito-idp.{self.region}.amazonaws.com/{self.pool}"
        self.domain = f"https://{self.prefix}.auth.{self.region}.amazoncognito.com"
        self.callback = self.origin + "/oauth2/callback"

    def start(self) -> tuple[str, str]:
        """Create one short-lived, browser-bound state, nonce and PKCE verifier."""
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        digest = hashlib.sha256(verifier.encode()).digest()
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": self.callback,
                "scope": "openid",
                "state": state,
                "nonce": nonce,
                "code_challenge_method": "S256",
                "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
            }
        )
        return self.domain + "/oauth2/authorize?" + query, cookie(
            FLOW, f"{state}.{nonce}.{verifier}", 300
        )

    def logout(self) -> str:
        """End the Cognito managed login session as well as the local cookie."""
        return (
            self.domain
            + "/logout?"
            + urlencode({"client_id": self.client_id, "logout_uri": self.origin + "/signed-out"})
        )

    def verify(self, token: str) -> dict:
        """Check RS256, issuer, audience, token lifetime, purpose and judge group."""
        if not token or len(token) > 3800:
            raise ValueError("Missing session")
        head = jwt.get_unverified_header(token)
        if head.get("alg") != "RS256" or not isinstance(head.get("kid"), str):
            raise ValueError("Unsupported token")
        if time.monotonic() >= self.renew:
            response = httpx.get(self.issuer + "/.well-known/jwks.json", timeout=3, trust_env=False)
            response.raise_for_status()
            self.keys = {
                k["kid"]: jwt.PyJWK.from_dict(k, algorithm="RS256").key
                for k in response.json()["keys"]
                if k.get("kty") == "RSA" and k.get("use") == "sig"
            }
            self.renew = time.monotonic() + 300
        if head["kid"] not in self.keys:
            raise ValueError("Unknown key")
        claims = jwt.decode(
            token,
            self.keys[head["kid"]],
            algorithms=["RS256"],
            issuer=self.issuer,
            audience=self.client_id,
            options={"require": ["sub", "iat", "exp", "token_use", "nonce"], "strict_aud": True},
        )
        if claims["token_use"] != "id" or claims["exp"] - claims["iat"] > 1200:
            raise ValueError("Invalid session")
        groups = claims.get("cognito:groups")
        if not isinstance(groups, list) or "fogbridge-judges" not in groups:
            raise PermissionError("Judge access required")
        return claims

    def finish(self, flow: str, state: str, code: str) -> str:
        """Redeem only the code associated with this browser, then discard other tokens."""
        if not re.fullmatch(r"[\w-]{43}\.[\w-]{43}\.[\w-]{43}", flow, re.ASCII):
            raise ValueError("Missing login flow")
        expected, nonce, verifier = flow.split(".")
        if not code or not hmac.compare_digest(expected, state):
            raise ValueError("Incorrect state")
        response = httpx.post(
            self.domain + "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "client_id": self.client_id,
                "code": code,
                "redirect_uri": self.callback,
                "code_verifier": verifier,
            },
            timeout=4,
            trust_env=False,
        )
        if response.status_code != 200:
            raise ValueError("Code rejected")
        token = response.json()["id_token"]
        if not hmac.compare_digest(self.verify(token)["nonce"], nonce):
            raise ValueError("Incorrect nonce")
        return cookie(SESSION, token, 1200)
