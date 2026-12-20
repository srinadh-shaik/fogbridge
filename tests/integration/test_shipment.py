"""Dry runs, role separation and deployment gates with local files and fake AWS clients."""

import argparse
import asyncio
import io
import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from botocore.exceptions import ClientError

from infra import release, ship
from tests.integration.test_sam_release_packaging import _build

ACCOUNT = "1" * 12
ID = "11111111-1111-1111-1111-111111111111"


def _release():
    return ship.Release(
        ACCOUNT,
        "a" * 64,
        {
            "region": "ap-south-1",
            "bucket": "example-dev-artifacts",
            "change_set_name": "fogbridge-dev-" + "b" * 64,
            "template": {"url": "https://example.invalid/approved"},
        },
        {"code": b"code", "template": b"template"},
    )


def _ids(rel):
    base = f"arn:aws:cloudformation:ap-south-1:{ACCOUNT}:"
    return rel.ids(
        base + "stack/fogbridge-dev/" + ID,
        base + "changeSet/" + rel.doc["change_set_name"] + "/" + ID,
    )


def _args(stage, apply=False, read=False, report=None):
    return argparse.Namespace(stage=stage, profile="example", apply=apply, read=read, report=report)


def test_refuse_development_and_changed_bytes(tmp_path, monkeypatch):
    """Even a matching local checksum must never authorize development artifacts."""
    args = _build(tmp_path)
    values = {
        "RELEASE_REPO": str(release.ROOT),
        "RELEASE_DIR": str(args.release),
        "AWS_REGION": args.region,
        "ARTIFACT_BUCKET": args.bucket,
        "SANDBOX_ACCOUNT": ACCOUNT,
        "APPROVED_COMMIT": args.commit,
        "TRUSTED_MANIFEST_SHA256": release.digest((args.release / "manifest.json").read_bytes()),
    }
    for k, v in values.items():
        monkeypatch.setenv(k, v)
    with patch.object(ship.subprocess, "run", wraps=ship.subprocess.run) as runner:
        import subprocess

        with pytest.raises(subprocess.CalledProcessError):
            ship.Release.load()
        assert "--development" not in runner.call_args.args[0]
    doc = json.loads((args.release / "manifest.json").read_bytes())
    doc["source"].update(mode="reviewed", dirty=False, reviewed_commit=args.commit)
    (args.release / "manifest.json").write_bytes(release.encode(doc))
    monkeypatch.setenv("TRUSTED_MANIFEST_SHA256", release.digest(release.encode(doc)))
    (args.release / "lambda.zip").write_bytes(b"changed")
    # Isolate the in-memory recheck after a simulated successful external verification.
    with (
        patch.object(
            ship.subprocess,
            "check_output",
            side_effect=[args.commit]
            + [
                (release.ROOT / name).read_bytes()
                for name in (
                    "infra/verify_release.py",
                    "infra/release.py",
                    "infra/package_runtime.py",
                    "tests/integration/__init__.py",
                    "tests/integration/deployment_policy.py",
                )
            ],
        ),
        patch.object(ship.subprocess, "run"),
    ):
        with pytest.raises(ValueError, match="Changed object"):
            ship.Release.load()


@pytest.mark.parametrize("stage", [*ship.GATES, *ship.GATES.values(), "verify", "monitor", "smoke"])
def test_default_offline(stage):
    """No profile or network use without explicit selection."""
    with (
        patch.object(ship.Release, "load", return_value=_release()),
        patch.object(ship, "Session") as session,
    ):
        assert ship.run(_args(stage))["dry_run"]
        session.assert_not_called()


@pytest.mark.parametrize(
    "region,account,principal",
    [
        ("us-east-1", ACCOUNT, "ArtifactPublisher"),
        ("ap-south-1", "2" * 12, "ArtifactPublisher"),
        ("ap-south-1", ACCOUNT, "ChangeSetPreparer"),
        ("ap-south-1", ACCOUNT, "user/fogbridge-developer"),
        ("ap-south-1", ACCOUNT, "root"),
    ],
)
def test_wrong_identity(region, account, principal):
    """Check both account and role even if the local profile name looks correct."""
    session = Mock()
    session.get_config_variable.return_value = region
    session.create_client.return_value.get_caller_identity.return_value = {
        "Account": account,
        "Arn": f"arn:aws:sts::{account}:assumed-role/FogBridge-Dev-{principal}/session",
    }
    with pytest.raises(ValueError):
        ship._identity(session, _release(), "publish")


def test_conditional_put_and_remote_hash():
    """Stop on conflicts or substitution. Publish in ZIP then template order."""
    s3 = Mock()
    rel = _release()
    s3.put_object.side_effect = lambda **kwargs: {"ChecksumSHA256": kwargs["ChecksumSHA256"]}
    ship._publish(s3, rel)
    assert [c.kwargs["Key"] for c in s3.put_object.call_args_list] == list(rel.objects)
    for call in s3.put_object.call_args_list:
        assert call.kwargs["IfNoneMatch"] == "*" and call.kwargs["ServerSideEncryption"] == "AES256"
        assert call.kwargs["ExpectedBucketOwner"] == ACCOUNT
    s3.get_object.side_effect = lambda **kw: {
        "Body": io.BytesIO(rel.objects[kw["Key"]]),
        "ServerSideEncryption": "AES256",
    }
    ship._remote(s3, rel)
    s3.get_object.side_effect = lambda **kw: {
        "Body": io.BytesIO(b"wrong"),
        "ServerSideEncryption": "AES256",
    }
    with pytest.raises(ValueError, match="checksum"):
        ship._remote(s3, rel)
    s3.put_object.reset_mock()
    s3.put_object.side_effect = ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
    with pytest.raises(ClientError):
        ship._publish(s3, rel)
    s3.put_object.assert_called_once()


@pytest.mark.parametrize("stage", ship.GATES)
def test_approval_boundary(stage, tmp_path, monkeypatch):
    """Reject missing, altered or expired reports and isolate the three write paths."""
    rel = _release()
    path = tmp_path / "report"
    ids = _ids(rel)
    data = {
        "manifest": rel.manifest_hash,
        "request": rel.request(),
        "stage": ship.GATES[stage],
        "account": ACCOUNT,
        "checked": int(time.time()),
        "ids": ids,
    }
    session = Mock()
    client = session.create_client.return_value
    session.get_config_variable.return_value = rel.doc["region"]
    client.get_caller_identity.return_value = {
        "Account": ACCOUNT,
        "Arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/FogBridge-Dev-{ship.ROLES[stage]}/session",
    }
    client.put_object.side_effect = lambda **kw: {"ChecksumSHA256": kw["ChecksumSHA256"]}
    client.get_object.side_effect = lambda **kw: {
        "Body": io.BytesIO(rel.objects[kw["Key"]]),
        "ServerSideEncryption": "AES256",
    }
    client.describe_stacks.side_effect = ClientError(
        {
            "Error": {
                "Code": "ValidationError",
                "Message": "Stack with id fogbridge-dev does not exist",
            }
        },
        "DescribeStacks",
    )
    client.create_change_set.return_value = {
        "StackId": ids["StackName"],
        "Id": ids["ChangeSetName"],
    }
    with (
        patch.object(ship.Release, "load", return_value=rel),
        patch.object(ship, "Session", return_value=session),
    ):
        with pytest.raises(ValueError):
            ship.run(_args(stage, apply=True))
        for invalid in (
            {"checked": 0},
            {"account": "other"},
            {"stage": "wrong"},
            {"manifest": "bad"},
            {"request": {}},
            {},
        ):
            raw = release.encode(data | invalid)
            path.write_bytes(raw)
            monkeypatch.setenv(
                "APPROVED_REPORT_SHA256", release.digest(raw) if invalid else "0" * 64
            )
            with pytest.raises(ValueError):
                ship.run(_args(stage, apply=True, report=path))
        session.create_client.assert_not_called()
        monkeypatch.setenv("APPROVED_REPORT_SHA256", release.digest(path.read_bytes()))
        ship.run(_args(stage, apply=True, report=path))
        assert client.put_object.call_count == (2 if stage == "publish" else 0)
        assert client.execute_change_set.called == (stage == "execute")
        assert client.create_change_set.called == (stage == "prepare")
        if stage == "execute":
            client.execute_change_set.assert_called_once_with(**ids)
        if stage == "prepare":
            client.create_change_set.assert_called_once_with(**rel.request())
            assert rel.request()["DisableValidation"] is False


def test_reject_cross_stack_and_failed_validation():
    """Never treat AccessDenied as absence, never execute failed validation."""
    cf = Mock()
    rel = _release()
    ids = _ids(rel)
    with pytest.raises(ValueError):
        rel.ids(ids["StackName"] + "-other", ids["ChangeSetName"])
    cf.describe_stacks.side_effect = ClientError(
        {"Error": {"Code": "AccessDenied"}}, "DescribeStacks"
    )
    with pytest.raises(ClientError):
        ship._absent(cf)
    cf.describe_stacks.side_effect = None
    cf.describe_stacks.return_value = {
        "Stacks": [
            {
                "StackId": ids["StackName"],
                "StackStatus": "REVIEW_IN_PROGRESS",
                "RoleARN": rel.request()["RoleARN"],
            }
        ]
    }
    cf.describe_change_set.return_value = {
        "StackId": ids["StackName"],
        "ChangeSetId": ids["ChangeSetName"],
        "Changes": [],
        "Parameters": rel.request()["Parameters"],
        "Status": "CREATE_COMPLETE",
        "ExecutionStatus": "AVAILABLE",
        "OnStackFailure": "ROLLBACK",
    }
    cf.describe_events.side_effect = [
        {"NextToken": "page"},
        {"OperationEvents": [{"ValidationStatus": "SKIPPED"}]},
    ]
    with pytest.raises(ValueError, match="validation"):
        ship._inspect(cf, rel, ids)
    cf.execute_change_set.assert_not_called()


def test_smoke_both_methods():
    """Expect signed success and gateway denial for each route."""
    api = Mock()
    api.call = AsyncMock(
        side_effect=[
            (403, {}, None),
            (200, {}, None),
            (403, {}, None),
            (
                200,
                {
                    "connection": {
                        "feasibility": "VERIFICATION_REQUIRED",
                        "remaining_margin_minutes": -10,
                    },
                    "recovery": {"status": "OPTIONS_FOUND"},
                },
                None,
            ),
        ]
    )
    with patch.object(asyncio, "sleep", new_callable=AsyncMock):
        assert asyncio.run(ship._smoke(api))["routes"] == 2
    assert [c.kwargs.get("signed", True) for c in api.call.call_args_list] == [
        False,
        True,
        False,
        True,
    ]


def test_hosting_isolation():
    """The front stack does not own another API, backend runtime or research data."""
    root = Path(__file__).resolve().parents[2]
    template = (root / "infra/demo/template.yaml").read_text()
    assert "AWS::ApiGateway" not in template and "AuthType: AWS_IAM" in template
    assert "SigningBehavior: always" in template and "AllowAdminCreateUserOnly: true" in template
    assert "InvokedViaFunctionUrl: true" in template
    assert "infra/demo" not in (root / "infra/runtime-files.txt").read_text()
    build = (root / "infra/demo/build.sh").read_text()
    assert "VITE_RESEARCH_MODE=false" in build and "VITE_DEMO_OAC=true" in build
    assert (
        "web/dist/index.html" in build
        and "web/dist/assets/" in build
        and "fog-stations" not in build
    )


def test_host_separation_and_dry_run(tmp_path):
    """Exercise host CLI against a local fake AWS executable with a synthetic account."""
    import os
    import subprocess

    host = release.ROOT / "infra/demo/host.sh"
    site = tmp_path / "site.zip"
    site.write_bytes(b"example")
    digest = release.digest(site.read_bytes())
    cli = tmp_path / "aws"
    cli.write_text("""#!/bin/bash
echo "$*" >> "$TRACE"
case "$*" in
  *get-caller-identity*) echo "arn:aws:sts::$SANDBOX_ACCOUNT:assumed-role/FogBridge-Dev-$ROLE/mock" ;;
  *describe-stacks*) echo dtest.cloudfront.net ;;
esac
""")
    cli.chmod(0o700)
    log = tmp_path / "trace"
    arn = f"arn:aws:cloudformation:ap-south-1:{ACCOUNT}"
    stack = f"{arn}:stack/fogbridge-dev-host/{ID}"
    change = f"{arn}:changeSet/fogbridge-dev-host-prepare-{digest}/{ID}"
    env = {
        "PATH": str(tmp_path) + ":" + os.environ["PATH"],
        "TRACE": str(log),
        "HOST_PROFILE": "test",
        "SANDBOX_ACCOUNT": ACCOUNT,
        "SITE_ZIP": str(site),
        "SITE_SHA256": digest,
        "SITE_TEMPLATE_SHA256": release.digest(host.with_name("template.yaml").read_bytes()),
        "ARTIFACT_BUCKET": "example-artifacts",
        "APPROVED_BUCKET": "example-artifacts",
        "HTTP_API_ID": "example123",
        "AWS_REGION": "ap-south-1",
        "APPROVED_REGION": "ap-south-1",
        "DOMAIN_PREFIX": "demo-test",
        "APPROVED_SITE_DOMAIN": "dtest.cloudfront.net",
        "HOST_STACK_ID": stack,
        "APPROVED_HOST_STACK_ID": stack,
        "HOST_CHANGE_ID": change,
        "APPROVED_HOST_CHANGE_ID": change,
    }

    def invoke(*args, **more):
        return subprocess.run(
            ["bash", str(host), *args], env=env | more, capture_output=True
        ).returncode

    assert invoke("publish") == 0 and not log.exists()
    assert invoke("publish", "--apply", APPROVED_REGION="us-east-1") != 0
    assert invoke("publish", "--apply", SITE_SHA256="b" * 64) != 0
    assert invoke("execute", "--apply") != 0 and not log.exists()
    assert invoke("publish", "--apply", APPROVED_HOST_ACTION="publish", ROLE="HostReviewer") != 0
    assert "put-object" not in log.read_text()
    for stage, role in [
        ("publish", "HostPublisher"),
        ("prepare", "HostPreparer"),
        ("activate", "HostPreparer"),
        ("execute", "HostExecutor"),
    ]:
        assert invoke(stage, "--apply", APPROVED_HOST_ACTION=stage, ROLE=role) == 0
    trace = log.read_text()
    assert "--if-none-match *" in trace and "fogbridge/host/" + digest in trace
    assert "ParameterKey=SiteDomain,ParameterValue=dtest.cloudfront.net" in trace
    assert trace.count("create-change-set") == 2 and trace.count("execute-change-set") == 1


def _processed_limits():
    source = json.loads((release.ROOT / "infra/template.yaml").read_bytes())
    api = source["Resources"]["FogBridgeHttpApi"]["Properties"]
    stage = {
        "ApiId": {"Ref": "FogBridgeHttpApi"},
        "StageName": api["StageName"],
        "AutoDeploy": True,
        "DefaultRouteSettings": api["DefaultRouteSettings"],
    }
    return stage, source["Resources"]["AssessmentLogGroup"]["Properties"], source["Conditions"]


def test_reviewed_dev_limits():
    """Accept both the reviewed SAM expressions and their resolved dev settings."""
    stage, logs, conditions = _processed_limits()
    ship._dev_limits(stage, logs, conditions)
    stage["DefaultRouteSettings"] = {"ThrottlingRateLimit": 1.0, "ThrottlingBurstLimit": 2}
    logs["RetentionInDays"] = 3
    ship._dev_limits(stage, logs, {})


@pytest.mark.parametrize(
    "key",
    [
        "StageName",
        "AutoDeploy",
        "ApiId",
        "DefaultRouteSettings",
        "ThrottlingRateLimit",
        "ThrottlingBurstLimit",
        "RetentionInDays",
    ],
)
def test_missing_dev_setting(key):
    """Reject incomplete stages, defaults and log retention."""
    stage, logs, conditions = _processed_limits()
    for target in (stage, stage["DefaultRouteSettings"], logs):
        if key in target:
            del target[key]
            break
    with pytest.raises(ValueError):
        ship._dev_limits(stage, logs, conditions)


@pytest.mark.parametrize(
    "key,value",
    [
        ("StageName", "dev"),
        ("AutoDeploy", 1),
        ("DefaultRouteSettings", []),
        ("ThrottlingRateLimit", 2),
        ("ThrottlingRateLimit", True),
        ("ThrottlingRateLimit", "1"),
        ("ThrottlingBurstLimit", 5),
        ("ThrottlingBurstLimit", 2.0),
        ("RetentionInDays", 7),
        ("RetentionInDays", None),
        ("RetentionInDays", "3"),
        ("ThrottlingRateLimit", {"Fn::If": ["IsDemo", 2, True]}),
        ("ThrottlingRateLimit", {"Fn::If": ["Other", 2, 1]}),
        ("ThrottlingBurstLimit", {"Fn::If": ["IsDemo", 2, 5]}),
        ("ThrottlingBurstLimit", {"Fn::If": ["IsDemo", 5, 2], "Ref": "override"}),
        ("RetentionInDays", {"Fn::If": ["IsDemo", 3]}),
        ("RetentionInDays", {"Fn::If": ["IsDemo", 7, {"Ref": "AWS::NoValue"}]}),
        ("RouteSettings", {"GET /health": {"ThrottlingRateLimit": 20}}),
        ("RouteSettings", {"POST /v1/assessments": {"ThrottlingBurstLimit": 10}}),
        ("RouteSettings", {"Fn::If": ["IsDemo", {}, {}]}),
        ("RouteSettings", None),
    ],
)
def test_unapproved_dev_setting(key, value):
    """Reject changed limits, type confusion, malformed expressions and route overrides."""
    stage, logs, conditions = _processed_limits()
    if key.startswith("Throttling"):
        stage["DefaultRouteSettings"][key] = value
    elif key == "RetentionInDays":
        logs[key] = value
    else:
        stage[key] = value
    with pytest.raises(ValueError):
        ship._dev_limits(stage, logs, conditions)


@pytest.mark.parametrize(
    "conditions", [{}, {"IsDemo": {"Fn::Equals": [{"Ref": "Environment"}, "dev"]}}]
)
def test_untrusted_processed_condition(conditions):
    """Never assume the dev branch from a condition name alone."""
    stage, logs, _ = _processed_limits()
    with pytest.raises(ValueError, match="expression"):
        ship._dev_limits(stage, logs, conditions)
