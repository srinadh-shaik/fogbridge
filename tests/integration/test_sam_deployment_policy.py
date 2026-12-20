"""Offline grant and mutation tests. These do not simulate AWS authorization."""

import json
import re
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from . import deployment_policy
from .test_sam_template import _API, _FUNCTION, _PARAMETERS, _TEMPLATE, _unique

_INPUTS = {
    "region": "ap-south-1",
    "account": "0" * 12,
    "bucket": "example-dev-artifacts",
    "prefix": "fogbridge/dev/",
    "stack": "fogbridge-dev",
    "template_sha256": "a1" * 32,
    "zip_sha256": "b2" * 32,
}
_POLICY = deployment_policy._POLICY
_ORIGINAL = _POLICY.read_text(encoding="utf-8")


def _render(**changes: str) -> str:
    return deployment_policy.render(**(_INPUTS | changes))


def _grants(**changes: str) -> dict:
    """Expand resources and detect action/resource collisions across statements."""
    output = _render(**changes)
    assert output == _render(**changes)
    assert not any(token in output for token in ("<", ">", "${", "?"))
    policy = json.loads(output, object_pairs_hook=_unique)
    assert policy.keys() == {"Version", "Statement"}
    assert policy["Version"] == "2012-10-17"
    statements = policy["Statement"]
    assert len(statements) == len({s["Sid"] for s in statements}) == 6
    grants = {}
    for s in statements:
        assert s.keys() == {"Sid", "Effect", "Action", "Resource", "Condition"}
        assert s["Effect"] == "Allow"
        assert isinstance(s["Action"], str) and "*" not in s["Action"]
        assert s["Condition"]["StringEquals"]["aws:RequestedRegion"] == _INPUTS["region"]
        resources = s["Resource"]
        for arn in resources if isinstance(resources, list) else [resources]:
            assert "*" not in arn or (arn.endswith("/*") and arn.count("*") == 1)
            pair = s["Action"], arn
            assert pair not in grants
            grants[pair] = s["Condition"]
    return grants


@pytest.mark.parametrize("account,bucket", [("0" * 12, "abc"), ("1" * 12, "x" * 63)])
def test_exact_permissions_and_cross_service_bindings(account: str, bucket: str) -> None:
    """Follow the approved template, role and change-set name across service boundaries."""
    grants = _grants(account=account, bucket=bucket)
    region = _INPUTS["region"]
    endpoint = {"aws:RequestedRegion": region}
    stack = f"arn:aws:cloudformation:{region}:{account}:stack/fogbridge-dev/*"
    role = f"arn:aws:iam::{account}:role/FogBridge-Dev-CloudFormationExecution"
    transform = f"arn:aws:cloudformation:{region}:aws:transform/Serverless-2016-10-31"
    create = grants.pop(("cloudformation:CreateChangeSet", stack))
    assert create.keys() == {"StringEquals", "ArnEquals", "Bool"}
    assert create["ArnEquals"] == {"cloudformation:RoleArn": role}
    assert create["Bool"] == {"cloudformation:DisableValidation": "false"}
    name = "fogbridge-dev-" + _INPUTS["template_sha256"]
    assert re.fullmatch("[A-Za-z][-a-zA-Z0-9]{0,127}", name)
    named = endpoint | {"cloudformation:ChangeSetName": name}
    url = create["StringEquals"].pop("cloudformation:TemplateUrl")
    assert create["StringEquals"] == named
    assert grants.pop(("cloudformation:DescribeChangeSet", stack)) == {"StringEquals": named}
    assert grants.pop(("cloudformation:DescribeStacks", stack)) == {"StringEquals": endpoint}
    assert grants.pop(("cloudformation:CreateChangeSet", transform)) == {"StringEquals": endpoint}
    assert grants.pop(("iam:PassRole", role)) == {
        "StringEquals": endpoint | {"iam:PassedToService": "cloudformation.amazonaws.com"}
    }
    template = "/fogbridge/dev/templates/" + _INPUTS["template_sha256"] + ".json"
    code = "/fogbridge/dev/code/" + _INPUTS["zip_sha256"] + ".zip"
    assert url == f"https://{bucket}.s3.{region}.amazonaws.com{template}"
    assert len(grants) == 2
    for path in (urlsplit(url).path, code):
        resource = f"arn:aws:s3:::{bucket}{path}"
        assert grants.pop(("s3:GetObject", resource)) == {
            "StringEquals": endpoint | {"s3:ResourceAccount": account},
            "Bool": {"aws:SecureTransport": "true"},
        }
    assert not grants


def test_stack_name_boundary() -> None:
    """Exercise the literal delimiter in the ARN glob, independent of IAM request context."""
    prefix = f"arn:aws:cloudformation:ap-south-1:{'0' * 12}:stack/"
    scopes = [arn for _, arn in _grants() if ":stack/" in arn]
    assert len(scopes) == 3
    for scope in scopes:
        assert fnmatchcase(prefix + "fogbridge-dev/new-id", scope)
        for other in ("fogbridge", "fogbridge-dev2", "fogbridge-dev-admin", "fogbridge-demo"):
            assert not fnmatchcase(prefix + other + "/new-id", scope)
        for wrong in (prefix.replace("0", "1"), prefix.replace("south-1", "south-2")):
            assert not fnmatchcase(wrong + "fogbridge-dev/new-id", scope)


def test_runtime_role_is_a_parameter_only() -> None:
    """Check the SAM assumptions used when excluding runtime and invocation grants."""
    assert _TEMPLATE["Transform"] == "AWS::Serverless-2016-10-31"
    assert _FUNCTION["Role"] == {"Ref": "LambdaExecutionRoleArn"}
    runtime = f"arn:aws:iam::{'0' * 12}:role/FogBridge-Dev-LambdaExecution"
    assert re.fullmatch(_PARAMETERS["LambdaExecutionRoleArn"]["AllowedPattern"], runtime)
    assert runtime not in _render()
    assert _API["Auth"] == {"EnableIamAuthorizer": True, "DefaultAuthorizer": "AWS_IAM"}
    assert _FUNCTION["CodeUri"] == "build/runtime/"
    paths = (_POLICY.parent / "runtime-files.txt").read_text().splitlines()
    assert len(paths) == 31
    assert all(
        p.startswith("backend/") and p.endswith(".py") and "predictor" not in p for p in paths
    )


@pytest.mark.parametrize(
    "key,values",
    [
        ("account", ["0" * 11, "1" * 13, "０" * 12, "0" * 12 + "\n", "0" * 11 + "*", "0:role/*"]),
        ("region", ["us-east-1", "ap-south-2", "ap-south-1\n", "ap-south-1:*"]),
        ("stack", ["fogbridge", "fogbridge-dev-2", "fogbridge-dev/*", "fogbridge-demo"]),
        (
            "prefix",
            [
                "fogbridge/",
                "fogbridge/dev",
                "/fogbridge/dev/",
                "fogbridge/dev2/",
                "fogbridge/dev/*",
                "fogbridge//dev/",
                "fogbridge/dev/../",
                "fogbridge%2fdev/",
            ],
        ),
        (
            "bucket",
            [
                "ab",
                "a" * 64,
                "-bad",
                "bad-",
                "Bucket",
                "a_b",
                "a.b",
                "1.2.3.4",
                "xn--x",
                "sthree-test",
                "amzn-s3-demo-test",
                "abc-s3alias",
                "abc--ol-s3",
                "abc--x-s3",
                "abc--table-s3",
                "abc-an",
                "abc.mrap",
                "abc/*",
                "abc\n",
                "abc?x",
                "abc:role/other",
                'abc","Resource":"*',
            ],
        ),
        ("template_sha256", ["A" * 64, "a" * 63, "a" * 65, "g" * 64, _INPUTS["zip_sha256"]]),
        ("zip_sha256", ["0" * 63 + "/", "a" * 64 + "\n", "../wrong", "0" * 63 + "?"]),
    ],
)
def test_invalid_inputs(key: str, values: list[str]) -> None:
    """Reject alternate scope, reserved bucket forms and ARN or URL injection."""
    for value in [*values, "", "*", "<missing>", "${aws:username}", None, 123]:
        with pytest.raises(ValueError):
            _render(**{key: value})


def _reject(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    assert raw != _ORIGINAL
    path = tmp_path / _POLICY.name
    path.write_text(raw, encoding="utf-8")
    monkeypatch.setattr(deployment_policy, "_POLICY", path)
    with pytest.raises(ValueError):
        _render()


@pytest.mark.parametrize(
    "action",
    [
        "*",
        "iam:*",
        "iam:CreateRole",
        "iam:DeleteRole",
        "iam:AttachRolePolicy",
        "iam:PutRolePolicy",
        "iam:CreatePolicy",
        "iam:UpdateAssumeRolePolicy",
        "sts:AssumeRole",
        "lambda:InvokeFunction",
        "lambda:UpdateFunctionCode",
        "apigateway:POST",
        "execute-api:Invoke",
        "kms:Decrypt",
        "s3:*",
        "s3:PutObject",
        "s3:DeleteObject",
        "s3:PutObjectAcl",
        "s3:ListBucket",
        "s3:PutBucketPolicy",
        "s3:DeleteBucket",
        "cloudformation:*",
        "cloudformation:ExecuteChangeSet",
        "cloudformation:DeleteChangeSet",
        "cloudformation:CreateStack",
        "cloudformation:UpdateStack",
        "cloudformation:DeleteStack",
        "cloudformation:ContinueUpdateRollback",
        "cloudformation:RollbackStack",
        "cloudformation:SetStackPolicy",
        "cloudformation:CancelUpdateStack",
        "cloudformation:ValidateTemplate",
        "cloudformation:TagResource",
    ],
)
def test_reject_added_actions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    """Reject both scalar substitutions and second actions on a reviewed resource."""
    original = '"cloudformation:DescribeStacks"'
    _reject(tmp_path, monkeypatch, _ORIGINAL.replace(original, json.dumps(action)))
    _reject(tmp_path, monkeypatch, _ORIGINAL.replace(original, f'[{original}, "{action}"]'))


@pytest.mark.parametrize(
    "old,new",
    [
        ("2012-10-17", "2008-10-17"),
        ('"Version":', '"Version":"2012-10-17","Version":'),
        ('"Effect":', '"Effect":"Deny","Effect":'),
        ('"s3:ResourceAccount":', '"s3:ResourceAccount":"*","s3:ResourceAccount":'),
        ('"Action":', '"NotAction":'),
        ('"Resource":', '"NotResource":'),
        ("<account>", "<unknown>"),
        ("<region>", "${aws:RequestedRegion}"),
        ("<bucket>", "other-bucket"),
        ("<prefix>", ""),
        ("<zip-sha256>.zip", "*"),
        ("<prefix>templates/<template-sha256>.json", "*"),
        ("<bucket>/<prefix>code/<zip-sha256>.zip", "<bucket>"),
        ("<stack>/*", "<stack>*"),
        ("stack/<stack>/*", "stack/*"),
        ("stack/<stack>/*", "changeSet/<stack>/*"),
        ("<account>:stack", "*:stack"),
        ("<region>:<account>", "*:<account>"),
        ("aws:transform/Serverless-2016-10-31", "*:transform/*"),
        ("<stack>-<template-sha256>", "<stack>-*"),
        ("https://<bucket>", "https://other"),
        ("StringEquals", "StringEqualsIfExists"),
        ("ArnEquals", "ArnLike"),
        ("cloudformation.amazonaws.com", "lambda.amazonaws.com"),
        ("cloudformation:DisableValidation", "cloudformation:Other"),
        ("FogBridge-Dev-CloudFormationExecution", "FogBridge-Dev-LambdaExecution"),
    ],
)
def test_reject_policy_mutations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, old: str, new: str
) -> None:
    """Check duplicate keys before parsing can erase them, plus scope and operator changes."""
    _reject(tmp_path, monkeypatch, _ORIGINAL.replace(old, new, 1))


@pytest.mark.parametrize(
    "target", ["*", "role/*", "role/Admin", "role/FogBridge-Dev-LambdaExecution"]
)
def test_reject_pass_role_retargeting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    """Mutate PassRole itself, independently of the stack RoleArn condition."""
    doc = json.loads(_ORIGINAL)
    grant = next(s for s in doc["Statement"] if s["Action"] == "iam:PassRole")
    grant["Resource"] = target if target == "*" else f"arn:aws:iam::<account>:{target}"
    _reject(tmp_path, monkeypatch, json.dumps(doc))


def test_reject_every_missing_condition(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No region, role, transport, name, URL or account check may be dropped."""
    for index, statement in enumerate(json.loads(_ORIGINAL)["Statement"]):
        for operator, checks in statement["Condition"].items():
            for key in checks:
                doc = json.loads(_ORIGINAL)
                condition = doc["Statement"][index]["Condition"]
                del condition[operator][key]
                if not condition[operator]:
                    del condition[operator]
                _reject(tmp_path, monkeypatch, json.dumps(doc))


def test_malformed_and_repeated_grants(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject unknown fields, malformed roots, missing grants and extra statements."""
    doc = json.loads(_ORIGINAL)
    grants = doc["Statement"]
    extra = grants[0] | {"Sid": "Duplicate"}
    for invalid in (
        None,
        {},
        [None],
        grants[:-1],
        grants * 2,
        [*grants, extra],
        [grants[0] | {"Principal": "*"}, *grants[1:]],
    ):
        _reject(tmp_path, monkeypatch, json.dumps(doc | {"Statement": invalid}))
    for raw in ("{", "[]", "null", json.dumps(doc | {"Id": "Extra"})):
        _reject(tmp_path, monkeypatch, raw)


def test_managed_policy_size(monkeypatch: pytest.MonkeyPatch) -> None:
    """Measure the worst case and exercise the exact rejection boundary."""
    options = {"bucket": "x" * 63}
    size = len(json.dumps(json.loads(_render(**options)), separators=(",", ":")))
    assert size <= deployment_policy._MANAGED_LIMIT == 6144
    monkeypatch.setattr(deployment_policy, "_MANAGED_LIMIT", size)
    _render(**options)
    monkeypatch.setattr(deployment_policy, "_MANAGED_LIMIT", size - 1)
    with pytest.raises(ValueError, match="size"):
        _render(**options)


def test_offline_cli(tmp_path: Path) -> None:
    """Only explicit arguments can affect stdout. Never accept role or output overrides."""

    def invoke(**options: str) -> subprocess.CompletedProcess:
        args = [
            arg for key, value in options.items() for arg in ("--" + key.replace("_", "-"), value)
        ]
        return subprocess.run(
            [sys.executable, "-IBS", deployment_policy.__file__, *args],
            cwd=tmp_path,
            env={"AWS_DEFAULT_REGION": "us-east-1", "AWS_ACCOUNT_ID": "9" * 12},
            text=True,
            capture_output=True,
            timeout=10,
        )

    valid = invoke(**_INPUTS)
    assert valid.returncode == 0 and valid.stdout == _render() and not valid.stderr
    for key in _INPUTS:
        partial = _INPUTS.copy()
        del partial[key]
        missing = invoke(**partial)
        assert missing.returncode == 2 and not missing.stdout
    for extra in (
        {"role_arn": f"arn:aws:iam::{'0' * 12}:role/Admin"},
        {"output": "policy.json"},
        {"bucket": "wrong/*"},
        {"template-sha256": "f" * 64},
    ):
        bad = invoke(**(_INPUTS | extra))
        assert bad.returncode == 2 and not bad.stdout
    assert not list(tmp_path.iterdir())
