"""Fixed-route, header-signed HTTP API transport shared by the demo and smoke tests."""

import asyncio
import json
import re
from dataclasses import dataclass

import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials

SCENARIOS = frozenset(
    """
    comfortable tight zero-margin missed-connection delayed-onward severe-fog
    cancelled-onward partial-cancellation diverted-alternative weather-unavailable
    history-unavailable stale-live overnight-recovery no-alternatives winter-disruption
    cancelled-incoming
""".split()
)


@dataclass(frozen=True)
class Gateway:
    """Construct both the signed and transmitted request from trusted values alone."""

    api_id: str
    region: str
    credentials: Credentials

    def __post_init__(self) -> None:
        if not re.fullmatch("[a-z0-9]{10}", self.api_id) or not re.fullmatch(
            "[a-z]{2}-[a-z]+-[0-9]", self.region
        ):
            raise ValueError("Invalid gateway configuration")

    async def call(
        self, client: httpx.AsyncClient, scenario: str | None, *, signed: bool = True
    ) -> tuple[int, dict, str | None]:
        """Fetch health or one simulation, with an absolute deadline and no redirects."""
        if scenario is None:
            method, path, body, headers = "GET", "/health", b"", {}
        else:
            if scenario not in SCENARIOS:
                raise ValueError("Unsupported scenario")
            method, path = "POST", "/v1/assessments"
            body = json.dumps(
                {"mode": "simulation", "scenario": scenario}, separators=(",", ":")
            ).encode()
            headers = {"Content-Type": "application/json"}
        host = f"{self.api_id}.execute-api.{self.region}.amazonaws.com"
        url = f"https://{host}{path}"
        headers.update({"Host": host, "Accept-Encoding": "identity"})
        async with asyncio.timeout(15):
            if signed:
                frozen = self.credentials.get_frozen_credentials()
                req = AWSRequest(method=method, url=url, data=body, headers=headers)
                SigV4Auth(frozen, "execute-api", self.region).add_auth(req)
                headers = dict(req.headers)
            async with client.stream(
                method, url, headers=headers, content=body, follow_redirects=False
            ) as res:
                status = res.status_code
                if status != 200 and not 400 <= status <= 599:
                    raise ValueError("Unexpected gateway response")
                retry = res.headers.get("retry-after", "")
                retry = retry if re.fullmatch("[0-9]{1,4}", retry) else None
                if res.headers.get("content-encoding", "identity") != "identity":
                    raise ValueError("Unexpected encoding")
                raw = bytearray()
                async for chunk in res.aiter_bytes():
                    if len(raw) + len(chunk) > 131072:
                        raise ValueError("Oversized response")
                    raw.extend(chunk)
                try:
                    doc = json.loads(raw.decode())
                    if not isinstance(doc, dict):
                        raise ValueError
                except (ValueError, RecursionError):
                    if status == 200:
                        raise
                    doc = {}
                if status != 200:
                    # Drop AWS diagnostics and never reflect authorization/signature failures.
                    error = doc.get("error")
                    if (
                        status not in (401, 403)
                        and isinstance(error, dict)
                        and re.fullmatch("[A-Z_]{2,64}", str(error.get("code", "")))
                        and isinstance(error.get("message"), str)
                        and isinstance(error.get("request_id"), str)
                    ):
                        safe = {k: error[k] for k in ("code", "message", "request_id")}
                        if isinstance(error.get("fields"), list):
                            safe["fields"] = [
                                {k: item[k] for k in ("field", "code", "message")}
                                for item in error["fields"]
                                if isinstance(item, dict)
                                and all(
                                    isinstance(item.get(k), str)
                                    for k in ("field", "code", "message")
                                )
                            ]
                        return status, {"error": safe}, retry
                    return status, {"error": {"message": "Gateway request failed."}}, retry
                if scenario is None:
                    if doc != {"status": "ok", "service": "fogbridge", "api_version": "v1"}:
                        raise ValueError("Unexpected health result")
                elif (
                    doc.get("mode") != "simulation"
                    or doc.get("scenario") != scenario
                    or doc.get("api_version") != "v1"
                ):
                    raise ValueError("Unexpected assessment")
                return status, doc, None
