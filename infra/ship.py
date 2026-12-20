"""Supervised dev release commands. Run from the integration checkout with python -m infra.ship."""

import argparse
import asyncio
import base64
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from botocore.session import Session

from infra import release
from infra.demo.signing import Gateway
from tests.integration.deployment_policy import render

STACK = "fogbridge-dev"
PREFIX = "fogbridge/dev/"
ROLES = {
    "publish": "ArtifactPublisher",
    "prepare": "ChangeSetPreparer",
    "execute": "ChangeSetExecutor",
    "smoke": "SmokeTester",
}
GATES = {"publish": "before-publish", "prepare": "before-prepare", "execute": "inspect"}
UUID = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"


def _require(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


@dataclass
class Release:
    """Immutable inputs from the clean review checkout, held in memory during publication."""

    account: str
    manifest_hash: str
    doc: dict
    objects: dict[str, bytes]

    @classmethod
    def load(cls) -> "Release":
        """Use only reviewed mode. Keep the independent source checkout untouched."""
        env = os.environ
        repo = Path(env["RELEASE_REPO"]).resolve(strict=True)
        folder = Path(env["RELEASE_DIR"])
        digest = env["TRUSTED_MANIFEST_SHA256"]
        account = env["SANDBOX_ACCOUNT"]
        region = env["AWS_REGION"]
        bucket = env["ARTIFACT_BUCKET"]
        commit = env["APPROVED_COMMIT"]
        _require(
            re.fullmatch("[a-f0-9]{40}", commit) and re.fullmatch("[0-9]{12}", account),
            "Invalid approval scope",
        )
        _require(
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
            == commit,
            "Wrong release checkout",
        )
        # Pre-check the verifier itself before running it from that checkout.
        for name in (
            "infra/verify_release.py",
            "infra/release.py",
            "infra/package_runtime.py",
            "tests/integration/__init__.py",
            "tests/integration/deployment_policy.py",
        ):
            _require(
                (repo / name).read_bytes()
                == subprocess.check_output(
                    ["git", "--no-replace-objects", "show", commit + ":" + name], cwd=repo
                ),
                "Changed review tooling",
            )
        subprocess.run(
            [
                sys.executable,
                "-IBS",
                "infra/verify_release.py",
                "--commit",
                commit,
                "--bucket",
                bucket,
                "--region",
                region,
                "--stack",
                STACK,
                "--prefix",
                PREFIX,
                "--release",
                str(folder),
                "--manifest-sha256",
                digest,
            ],
            cwd=repo,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        raw = (folder / "manifest.json").read_bytes()
        _require(release.digest(raw) == digest, "Manifest changed")
        doc = release.decode(raw)
        _require(
            doc["source"]["reviewed_commit"] == commit
            and doc["source"]["mode"] == "reviewed"
            and doc["source"]["dirty"] is False
            and doc["simulation_only"] is True
            and doc["authorization"] == "AWS_IAM",
            "Unapproved release",
        )
        render(
            account=account,
            region=region,
            bucket=bucket,
            prefix=PREFIX,
            stack=STACK,
            zip_sha256=doc["zip"]["sha256"],
            template_sha256=doc["template"]["sha256"],
        )
        _require(
            doc["bucket"] == bucket
            and doc["region"] == region
            and doc["prefix"] == PREFIX
            and doc["stack"] == STACK,
            "Scope mismatch",
        )
        objects = {}
        for name, file, kind, extension in (
            ("zip", "lambda.zip", "code", "zip"),
            ("template", "template.json", "templates", "json"),
        ):
            data = (folder / file).read_bytes()
            key = f"{PREFIX}{kind}/{release.digest(data)}.{extension}"
            _require(
                doc[name]["key"] == key and release.digest(data) == doc[name]["sha256"],
                "Changed object or key",
            )
            objects[key] = data
        return cls(account, digest, doc, objects)

    def request(self) -> dict:
        """Reconstruct the sole authorized CREATE request instead of accepting arbitrary input."""
        role = f"arn:aws:iam::{self.account}:role/FogBridge-Dev-"
        return {
            "StackName": STACK,
            "ChangeSetName": self.doc["change_set_name"],
            "ChangeSetType": "CREATE",
            "TemplateURL": self.doc["template"]["url"],
            "RoleARN": role + "CloudFormationExecution",
            "DisableValidation": False,
            "OnStackFailure": "ROLLBACK",
            "Parameters": [
                {"ParameterKey": k, "ParameterValue": v}
                for k, v in {
                    "Environment": "dev",
                    "DemoOrigin": "",
                    "EnableReservedConcurrency": "false",
                    "LambdaExecutionRoleArn": role + "LambdaExecution",
                }.items()
            ],
        }

    def ids(self, stack: str, change: str) -> dict:
        """Accept full physical IDs for exactly this release."""
        base = f"arn:aws:cloudformation:{self.doc['region']}:{self.account}:"
        for arn, part in (
            (stack, "stack/" + STACK),
            (change, "changeSet/" + self.doc["change_set_name"]),
        ):
            _require(
                re.fullmatch(re.escape(base + part + "/") + UUID, arn)
                and arn.split("/")[-1].replace("-", "").strip("0"),
                "Unexpected physical ID",
            )
        return {"StackName": stack, "ChangeSetName": change}


def _client(session: Session, service: str, region: str):
    return session.create_client(
        service,
        region_name=region,
        config=Config(
            ignore_configured_endpoint_urls=True,
            retries={"total_max_attempts": 1},
            connect_timeout=4,
            read_timeout=30,
        ),
    )


def _identity(session: Session, rel: Release, stage: str) -> None:
    region = rel.doc["region"]
    _require(session.get_config_variable("region") == region, "Wrong profile region")
    caller = _client(session, "sts", region).get_caller_identity()
    role = ROLES.get(stage, "ReleaseReviewer")
    prefix = f"arn:aws:sts::{rel.account}:assumed-role/FogBridge-Dev-{role}/"
    _require(
        caller["Account"] == rel.account and caller["Arn"].startswith(prefix),
        "Wrong account or role",
    )


def _remote(s3, rel: Release) -> None:
    for key, expected in rel.objects.items():
        result = s3.get_object(Bucket=rel.doc["bucket"], Key=key, ExpectedBucketOwner=rel.account)
        with result["Body"] as body:
            _require(
                result.get("ServerSideEncryption") == "AES256"
                and body.read(len(expected) + 1) == expected,
                "Remote checksum or encryption mismatch",
            )


def _publish(s3, rel: Release) -> None:
    for key, data in rel.objects.items():
        checksum = base64.b64encode(bytes.fromhex(release.digest(data))).decode()
        result = s3.put_object(
            Bucket=rel.doc["bucket"],
            Key=key,
            Body=data,
            ExpectedBucketOwner=rel.account,
            IfNoneMatch="*",
            ServerSideEncryption="AES256",
            ChecksumSHA256=checksum,
        )
        _require(result.get("ChecksumSHA256") == checksum, "Missing or changed S3 checksum")


def _absent(cf) -> None:
    try:
        cf.describe_stacks(StackName=STACK)
    except ClientError as exc:
        error = exc.response["Error"]
        if (
            error["Code"] == "ValidationError"
            and error["Message"] == f"Stack with id {STACK} does not exist"
        ):
            return
        raise
    raise ValueError("Stack name already in use")


def _bucket(s3, rel: Release, publish: bool) -> None:
    kw = {"Bucket": rel.doc["bucket"], "ExpectedBucketOwner": rel.account}
    _require(
        s3.get_bucket_location(**kw)["LocationConstraint"] == rel.doc["region"], "Bucket region"
    )
    block = s3.get_public_access_block(**kw)["PublicAccessBlockConfiguration"]
    _require(len(block) == 4 and all(block.values()), "Public access configuration")
    _require(
        s3.get_bucket_ownership_controls(**kw)["OwnershipControls"]["Rules"]
        == [{"ObjectOwnership": "BucketOwnerEnforced"}],
        "Ownership controls",
    )
    _require(not s3.get_bucket_versioning(**kw).get("Status"), "Review changed versioning")
    rules = s3.get_bucket_encryption(**kw)["ServerSideEncryptionConfiguration"]["Rules"]
    _require(
        len(rules) == 1
        and rules[0]["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"] == "AES256",
        "Bucket encryption",
    )
    rules = s3.get_bucket_lifecycle_configuration(**kw)["Rules"]
    _require(
        not any(
            rule["Status"] == "Enabled" and ("Expiration" in rule or "Transitions" in rule)
            for rule in rules
        ),
        "Review lifecycle before release",
    )
    mode = "publish" if publish else "frozen"
    raw = (Path(os.environ["POLICY_DIR"]) / f"bucket-{mode}.json").read_bytes()
    policy = release.decode(raw)
    actual = release.decode(s3.get_bucket_policy(**kw)["Policy"].encode())
    _require(
        actual == policy and len(policy["Statement"]) > 0,
        "Bucket policy differs from approved phase",
    )
    _require(
        all(
            s["Effect"] == "Deny"
            and s["Principal"] == "*"
            and s["Resource"] == f"arn:aws:s3:::{kw['Bucket']}/{PREFIX}*"
            for s in policy["Statement"]
        ),
        "Bucket scope",
    )
    by_id = {s["Sid"]: s for s in policy["Statement"]}
    _require(
        {"s3:DeleteObject", "s3:DeleteObjectVersion", "s3:ReplicateObject", "s3:ReplicateDelete"}
        == set(by_id["KeepReleaseBytes"]["Action"])
        and "Condition" not in by_id["KeepReleaseBytes"],
        "No delete protection",
    )
    if publish:
        _require(
            by_id["CreateOnly"]["Condition"] == {"Null": {"s3:if-none-match": "true"}}
            and by_id["PublisherOnly"]["Condition"]
            == {
                "ArnNotEquals": {
                    "aws:PrincipalArn": f"arn:aws:iam::{rel.account}:role/FogBridge-Dev-ArtifactPublisher"
                }
            }
            and all(
                by_id[k]["Action"] == "s3:PutObject"
                for k in ("PublisherOnly", "CreateOnly", "NoCopy", "RequireTLS", "RequireSSES3")
            ),
            "Publisher scope",
        )
    else:
        _require(
            by_id["NoPublication"]["Action"] == "s3:PutObject"
            and "Condition" not in by_id["NoPublication"],
            "Missing freeze",
        )


def _pages(call, field: str, **params) -> list:
    items = []
    while True:
        page = call(**params)
        items.extend(page.get(field, []))
        if not page.get("NextToken"):
            return items
        params["NextToken"] = page["NextToken"]


def _inspect(cf, rel: Release, ids: dict) -> dict:
    stack = cf.describe_stacks(StackName=ids["StackName"])["Stacks"][0]
    request = rel.request()
    _require(
        stack["StackId"] == ids["StackName"]
        and stack["StackStatus"] == "REVIEW_IN_PROGRESS"
        and stack.get("RoleARN") == request["RoleARN"],
        "Unexpected review stack or role",
    )
    cs = cf.describe_change_set(**ids)
    _require(
        cs["StackId"] == ids["StackName"]
        and cs["ChangeSetId"] == ids["ChangeSetName"]
        and cs["Status"] == "CREATE_COMPLETE"
        and cs["ExecutionStatus"] == "AVAILABLE"
        and cs.get("OnStackFailure") == "ROLLBACK"
        and not cs.get("Capabilities")
        and not cs.get("ImportExistingResources")
        and not cs.get("IncludeNestedStacks")
        and not cs.get("NotificationARNs")
        and not cs.get("Tags")
        and len(cs["Parameters"]) == 4
        and {p["ParameterKey"]: p["ParameterValue"] for p in cs["Parameters"]}
        == {p["ParameterKey"]: p["ParameterValue"] for p in request["Parameters"]},
        "Unsafe change set",
    )
    changes = cs["Changes"]
    if cs.get("NextToken"):
        changes += _pages(cf.describe_change_set, "Changes", NextToken=cs["NextToken"], **ids)
    events = _pages(cf.describe_events, "OperationEvents", ChangeSetName=ids["ChangeSetName"])
    _require(
        not any(
            e.get("ValidationStatus")
            or e.get("EventType") in ("VALIDATION_ERROR", "HOOK_INVOCATION_ERROR")
            or e.get("OperationStatus") == "FAILED"
            for e in events
        ),
        "Failed or skipped validation",
    )

    def template(stage: str) -> dict:
        body = cf.get_template(**ids, TemplateStage=stage)["TemplateBody"]
        return release.decode(body.encode()) if isinstance(body, str) else body

    original = template("Original")
    _require(
        release.encode(original) == rel.objects[rel.doc["template"]["key"]], "Original differs"
    )
    processed = template("Processed")
    _resources(processed["Resources"], changes, rel, processed.get("Conditions", {}))
    return {
        "ids": ids,
        "original": original,
        "processed": processed,
        "changes": changes,
        "events": events,
        "parameters": cs["Parameters"],
        "role": stack["RoleARN"],
    }


def _dev_limits(stage: dict, logs: dict, conditions: dict) -> None:
    """Accept resolved dev limits or the exact SAM expressions for the reviewed dev request."""
    _require(
        isinstance(stage, dict)
        and stage.get("StageName") == "$default"
        and stage.get("AutoDeploy") is True
        and stage.get("ApiId") == {"Ref": "FogBridgeHttpApi"}
        and stage.get("RouteSettings", {}) == {},
        "Invalid stage or unexpected route overrides",
    )
    defaults = stage.get("DefaultRouteSettings")
    _require(isinstance(defaults, dict) and isinstance(logs, dict), "Missing dev settings")

    # _inspect has already matched Environment=dev against the approved request.
    # Never select a false branch solely on the basis of the condition's name.
    for key, value, demo, dev in (
        ("ThrottlingRateLimit", defaults.get("ThrottlingRateLimit"), 2, 1),
        ("ThrottlingBurstLimit", defaults.get("ThrottlingBurstLimit"), 5, 2),
        ("RetentionInDays", logs.get("RetentionInDays"), 7, 3),
    ):
        if isinstance(value, dict):
            _require(
                isinstance(conditions, dict)
                and conditions.get("IsDemo") == {"Fn::Equals": [{"Ref": "Environment"}, "demo"]}
                and release.encode(value) == release.encode({"Fn::If": ["IsDemo", demo, dev]}),
                f"Unexpected dev expression for {key}",
            )
        else:
            # JSON booleans compare equal to integers in Python. Only the rate is a double.
            numeric = type(value) is int or (key == "ThrottlingRateLimit" and type(value) is float)
            _require(numeric and value == dev, f"Invalid dev {key}")


def _resources(resources: dict, changes: list, rel: Release, conditions: dict) -> None:
    expected = {
        "AssessmentFunction": "AWS::Lambda::Function",
        "AssessmentLogGroup": "AWS::Logs::LogGroup",
        "FogBridgeHttpApi": "AWS::ApiGatewayV2::Api",
        "FogBridgeHttpApiApiGatewayDefaultStage": "AWS::ApiGatewayV2::Stage",
        "AssessmentFunctionHealthPermission": "AWS::Lambda::Permission",
        "AssessmentFunctionAssessmentPermission": "AWS::Lambda::Permission",
    }
    _require(
        {name: r["Type"] for name, r in resources.items()} == expected
        and len(changes) == len(expected),
        "Resource inventory",
    )
    added = {}
    for item in changes:
        change = item["ResourceChange"]
        _require(
            change["Action"] == "Add" and change.get("Replacement", "False") == "False",
            "Non-additive change",
        )
        added[change["LogicalResourceId"]] = change["ResourceType"]
    _require(added == expected, "Unexpected changes")
    props = {k: r.get("Properties") for k, r in resources.items()}
    _require(all(isinstance(props[k], dict) for k in expected), "Missing resource properties")
    fn = props["AssessmentFunction"]
    _require(
        fn["Code"] == {"S3Bucket": rel.doc["bucket"], "S3Key": rel.doc["zip"]["key"]}
        and fn["Handler"] == rel.doc["lambda"]["handler"]
        and fn["Role"] == {"Ref": "LambdaExecutionRoleArn"}
        and not {"Environment", "Layers", "VpcConfig"} & fn.keys(),
        "Unexpected Lambda",
    )
    _dev_limits(
        props["FogBridgeHttpApiApiGatewayDefaultStage"], props["AssessmentLogGroup"], conditions
    )
    body = props["FogBridgeHttpApi"]["Body"]
    _require(
        body["components"]["securitySchemes"]["AWS_IAM"]["x-amazon-apigateway-authtype"]
        == "awsSigv4"
        and set(body["paths"]) == {"/health", "/v1/assessments"},
        "Unexpected gateway",
    )
    for path, method, name in (
        ("/health", "get", "Health"),
        ("/v1/assessments", "post", "Assessment"),
    ):
        ops = body["paths"][path]
        integration = ops[method]["x-amazon-apigateway-integration"]
        perm = props[f"AssessmentFunction{name}Permission"]
        _require(
            set(ops) == {method}
            and ops[method]["security"] == [{"AWS_IAM": []}]
            and integration["type"] == "aws_proxy"
            and integration["payloadFormatVersion"] == "2.0"
            and "credentials" not in integration
            and "${AssessmentFunction.Arn}" in integration["uri"]["Fn::Sub"]
            and perm["Principal"] == "apigateway.amazonaws.com"
            and perm["Action"] == "lambda:InvokeFunction"
            and perm["FunctionName"] == {"Ref": "AssessmentFunction"}
            and perm["SourceArn"]["Fn::Sub"][0].endswith("/" + method.upper() + path)
            and perm["SourceArn"]["Fn::Sub"][1]["__ApiId__"] == {"Ref": "FogBridgeHttpApi"},
            "Unsafe route",
        )


def _approval(stage: str, rel: Release, path: Path) -> dict:
    # Trust comes from the independent protected record, never an adjacent checksum.
    raw = path.read_bytes()
    _require(release.digest(raw) == os.environ["APPROVED_REPORT_SHA256"], "Wrong review digest")
    report = release.decode(raw)
    _require(
        report["stage"] == GATES[stage]
        and report["manifest"] == rel.manifest_hash
        and report["account"] == rel.account
        and report["request"] == rel.request()
        and 0 <= time.time() - report["checked"] < 600,
        "Stale or unrelated approval",
    )
    if stage == "execute":
        return rel.ids(report["ids"]["StackName"], report["ids"]["ChangeSetName"])
    return {}


def _monitor(cf, rel: Release) -> dict:
    ids = rel.ids(os.environ["STACK_ID"], os.environ["CHANGE_SET_ID"])
    for _ in range(120):
        stack = cf.describe_stacks(StackName=ids["StackName"])["Stacks"][0]
        _require(stack["StackId"] == ids["StackName"], "Unexpected stack")
        status = stack["StackStatus"]
        if status == "CREATE_COMPLETE":
            outputs = {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}
            inventory = _pages(
                cf.list_stack_resources, "StackResourceSummaries", StackName=ids["StackName"]
            )
            api = outputs["HttpApiId"]
            _require(
                any(
                    x["LogicalResourceId"] == "FogBridgeHttpApi" and x["PhysicalResourceId"] == api
                    for x in inventory
                ),
                "API mismatch",
            )
            return {"outputs": outputs, "resources": inventory}
        if status not in ("CREATE_IN_PROGRESS", "ROLLBACK_IN_PROGRESS"):
            events = _pages(cf.describe_stack_events, "StackEvents", StackName=ids["StackName"])
            sys.stderr.write(
                json.dumps([(e["LogicalResourceId"], e["ResourceStatus"]) for e in events]) + "\n"
            )
            raise ValueError("Check stack recovery: " + status)
        time.sleep(10)
    raise ValueError("Monitor timed out. Inspect before resuming.")


async def _smoke(api: Gateway) -> dict:
    async with httpx.AsyncClient(trust_env=False, timeout=15) as client:
        for scenario in (None, "winter-disruption"):
            status, body, _ = await api.call(client, scenario, signed=False)
            _require(status == 403, "Expected unsigned gateway denial")
            await asyncio.sleep(1.1)
            status, body, _ = await api.call(client, scenario)
            _require(status == 200, "Signed invocation failed")
            if scenario:
                _require(
                    body["connection"]["feasibility"] == "VERIFICATION_REQUIRED"
                    and body["connection"]["remaining_margin_minutes"] == -10
                    and body["recovery"]["status"] == "OPTIONS_FOUND",
                    "Unexpected scenario result",
                )
    return {"signed": 200, "unsigned": 403, "routes": 2}


def run(args: argparse.Namespace) -> dict:
    """Keep dry runs entirely offline and enforce distinct read and mutation controls."""
    rel = Release.load()
    stage = args.stage
    report = {
        "stage": stage,
        "account": rel.account,
        "request": rel.request(),
        "manifest": rel.manifest_hash,
        "keys": list(rel.objects),
    }
    if not args.apply and not args.read:
        return report | {"dry_run": True}
    _require(bool(args.apply) == (stage in GATES), "Wrong action flag")
    ids = {}
    if args.apply:
        _require(args.report, "Independent report required")
        ids = _approval(stage, rel, args.report)
    _require(args.profile, "Use an explicit role profile")
    session = Session(profile=args.profile)
    _identity(session, rel, stage)
    region = rel.doc["region"]
    if stage == "smoke":
        return asyncio.run(
            _smoke(Gateway(os.environ["HTTP_API_ID"], region, session.get_credentials()))
        )
    if stage == "publish":
        _publish(_client(session, "s3", region), rel)
        return {"published": list(rel.objects)}
    cf = _client(session, "cloudformation", region)
    if stage == "execute":
        cf.execute_change_set(**ids)
        return ids
    if stage == "monitor":
        return _monitor(cf, rel)
    s3 = _client(session, "s3", region)
    if stage in ("before-publish", "before-prepare", "inspect"):
        _bucket(s3, rel, stage == "before-publish")
    if stage != "before-publish":
        _remote(s3, rel)
    if stage in ("before-publish", "before-prepare", "prepare"):
        _absent(cf)
    if stage == "prepare":
        result = cf.create_change_set(**rel.request())
        return rel.ids(result["StackId"], result["Id"])
    if stage == "inspect":
        ids = rel.ids(os.environ["STACK_ID"], os.environ["CHANGE_SET_ID"])
        report.update(_inspect(cf, rel, ids))
    return report | {"checked": int(time.time())}


def main() -> None:
    """Emit review material on stdout. Never print credentials or AWS exception bodies."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("stage", choices=[*GATES, *GATES.values(), "verify", "monitor", "smoke"])
    parser.add_argument("--profile")
    parser.add_argument("--report", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--read", action="store_true")
    mode.add_argument("--apply", action="store_true")
    try:
        sys.stdout.write(
            json.dumps(run(parser.parse_args()), indent=2, default=str, allow_nan=False) + "\n"
        )
    except ClientError as exc:
        parser.error(f"{exc.operation_name} failed: {exc.response['Error']['Code']}")
    except (
        OSError,
        KeyError,
        ValueError,
        TypeError,
        BotoCoreError,
        subprocess.SubprocessError,
        httpx.HTTPError,
        TimeoutError,
    ) as exc:
        parser.error(str(exc) if isinstance(exc, (ValueError, KeyError)) else type(exc).__name__)


if __name__ == "__main__":
    main()
