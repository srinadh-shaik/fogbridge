"""Render one dev preparation proposal to stdout. Offline checks only, no IAM evaluation."""

import argparse
import json
import re
import sys
from pathlib import Path

_POLICY = Path(__file__).resolve().parents[2] / "infra/FogBridgeDevDeploymentPreparationPolicy.json"
_MANAGED_LIMIT = 6144


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _validate(policy: object) -> None:
    """Bind every reviewed action to its complete target and required condition set."""
    if (
        not isinstance(policy, dict)
        or policy.keys() != {"Version", "Statement"}
        or policy["Version"] != "2012-10-17"
        or not isinstance(policy["Statement"], list)
    ):
        raise ValueError("unexpected policy structure")

    role = "arn:aws:iam::<account>:role/FogBridge-Dev-CloudFormationExecution"
    stack = "arn:aws:cloudformation:<region>:<account>:stack/<stack>/*"
    transform = "arn:aws:cloudformation:<region>:aws:transform/Serverless-2016-10-31"
    template = "<prefix>templates/<template-sha256>.json"
    bucket = "arn:aws:s3:::<bucket>/"
    url = "https://<bucket>.s3.<region>.amazonaws.com/" + template
    region = {"aws:RequestedRegion": "<region>"}
    named = region | {"cloudformation:ChangeSetName": "<stack>-<template-sha256>"}
    create = "cloudformation:CreateChangeSet"
    grants = {
        "ReadPublishedArtifacts": (
            "s3:GetObject",
            [bucket + template, bucket + "<prefix>code/<zip-sha256>.zip"],
            {
                "StringEquals": region | {"s3:ResourceAccount": "<account>"},
                "Bool": {"aws:SecureTransport": "true"},
            },
        ),
        "PrepareReviewedTemplate": (
            create,
            stack,
            {
                "StringEquals": named | {"cloudformation:TemplateUrl": url},
                "ArnEquals": {"cloudformation:RoleArn": role},
                "Bool": {"cloudformation:DisableValidation": "false"},
            },
        ),
        "UseSamTransform": (create, transform, {"StringEquals": region}),
        "InspectPreparedChangeSet": (
            "cloudformation:DescribeChangeSet",
            stack,
            {"StringEquals": named},
        ),
        "CheckStackStatus": ("cloudformation:DescribeStacks", stack, {"StringEquals": region}),
        "PassCloudFormationRole": (
            "iam:PassRole",
            role,
            {"StringEquals": region | {"iam:PassedToService": "cloudformation.amazonaws.com"}},
        ),
    }
    for statement in policy["Statement"]:
        if not isinstance(statement, dict) or statement.keys() != {
            "Sid",
            "Effect",
            "Action",
            "Resource",
            "Condition",
        }:
            raise ValueError("unexpected statement structure")
        sid = statement["Sid"]
        if not isinstance(sid, str) or sid not in grants or statement["Effect"] != "Allow":
            raise ValueError("duplicate or unexpected statement")
        actual = statement["Action"], statement["Resource"], statement["Condition"]
        if actual != grants.pop(sid):
            raise ValueError(f"unapproved grant in {sid}")
    if grants:
        raise ValueError("missing statement")


def render(
    *,
    region: str,
    account: str,
    bucket: str,
    prefix: str,
    stack: str,
    template_sha256: str,
    zip_sha256: str,
) -> str:
    """Render one reviewed pair of object keys using explicit, syntactically safe inputs.

    Account and bucket ownership, digest provenance and AWS authorization require
    independent verification. The service role is derived and cannot be supplied.
    """
    if region != "ap-south-1" or stack != "fogbridge-dev" or prefix != "fogbridge/dev/":
        raise ValueError("unapproved dev region, stack or prefix")
    if not isinstance(account, str) or not re.fullmatch("[0-9]{12}", account):
        raise ValueError("expected twelve ASCII account digits")
    # Only shared-namespace, dot-free names for regional virtual-hosted HTTPS.
    if (
        not isinstance(bucket, str)
        or not re.fullmatch("[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket)
        or bucket.startswith(("xn--", "sthree-", "amzn-s3-demo-"))
        or bucket.endswith(("-s3alias", "--ol-s3", "--x-s3", "--table-s3", "-an"))
    ):
        raise ValueError("unsupported artifact bucket name")
    for digest in (template_sha256, zip_sha256):
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("expected lowercase SHA-256 hex")
    if template_sha256 == zip_sha256:
        raise ValueError("expected distinct template and ZIP digests")

    policy = json.loads(_POLICY.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    _validate(policy)
    replacements = {
        "<region>": region,
        "<account>": account,
        "<bucket>": bucket,
        "<prefix>": prefix,
        "<stack>": stack,
        "<template-sha256>": template_sha256,
        "<zip-sha256>": zip_sha256,
    }
    # Only approved ASCII tokens can enter the validated JSON. No token contains whitespace.
    compact = json.dumps(policy, separators=(",", ":"), sort_keys=True)
    for marker, value in replacements.items():
        compact = compact.replace(marker, value)
    if any(marker in compact for marker in ("<", ">", "${")):
        raise ValueError("unresolved placeholder")
    if len(compact) > _MANAGED_LIMIT:
        raise ValueError("managed policy size exceeded")
    return json.dumps(json.loads(compact), indent=2, sort_keys=True) + "\n"


def main() -> None:
    """Write a single proposal without loading profiles or saving rendered files."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("region", "account", "bucket", "prefix", "stack", "template-sha256", "zip-sha256"):
        parser.add_argument("--" + name, required=True, action="append")
    args = vars(parser.parse_args())
    if any(len(values) != 1 for values in args.values()):
        parser.error("supply each input exactly once")
    try:
        sys.stdout.write(render(**{key: values[0] for key, values in args.items()}))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
