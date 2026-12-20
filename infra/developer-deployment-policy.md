# FogBridge dev change-set preparation

**Offline proposal only. Attachment, change-set creation and execution are blocked.**

Policy was NOT validated against AWS.
Manual administrative review and AWS-side
authorization verification are required before
attachment or use.

[Developer identity policy template](FogBridgeDevDeploymentPreparationPolicy.json) ·
[Offline renderer](../tests/integration/deployment_policy.py) ·
[Regression tests](../tests/integration/test_sam_deployment_policy.py)

Every AWS procedure below is a **future, unexecuted proposal requiring separate
authorization**. This review authorizes no account access. The only runnable
example is local. There is no execution policy, attachment script or new SAM resource.

## Basis and scope

[ADR-006](../docs/decisions.md#adr-006--aws-sam-for-serverless-infrastructure)
supersedes the earlier CDK plan. The [template](template.yaml) and
[local checks](README.md#local-checks) define the simulation deployment.
The [architecture](../docs/architecture.md) also describes future features.
CI runs Python tests and lint. It confers no deployment authority.

| Evidence | What to rely on for review |
| --- | --- |
| Repository | One SAM HTTP API, one x86_64 Python 3.12 ZIP function and one explicit log group. The [gateway review](gateway-policy.md) references both role names, dev region and private reads under `fogbridge/dev/`. It has two independently unapproved gateway proposals for the **CloudFormation role**. |
| Owner report only | Private artifact bucket, Block Public Access, bucket-owner-enforced ownership, SSE-S3, versioning disabled and seven-day incomplete multipart cleanup. External `FogBridge-Dev-CloudFormationExecution` and `FogBridgeDevCloudFormationPolicy`. No account, owner, path, trust, policy contents, attachment, lifecycle or effective access was verified. |
| New proposal | Reserve stack **`fogbridge-dev`** exclusively in the intended sandbox account in `ap-south-1`. That string is already the resolved API title. No deployment stack name is pinned by SAM. Use root-path roles, a dot-free bucket, the two key formats below and one change-set name per packaged template. Confirm all choices before use. |

The runtime role name **`FogBridge-Dev-LambdaExecution`** comes from the
[gateway review](gateway-policy.md#authorization-gates-for-a-future-administrator).
The template's required `LambdaExecutionRoleArn` checks ARN syntax and accepts
other names and paths. There is no default or deployed-role evidence. Verify the
exact approved ARN independently.

## Decision and alternatives

Select **C**, with explicit packaging of the SAM input, trusted publication and
a separate administrator-supervised execution decision. Keep developer credentials
out of publishing, bootstrap and execution. No broad administrator policy is assumed.

| Option | Authority, credential exposure and isolation | Integrity, approval, recovery and cost | Sandbox fit |
| --- | --- | --- | --- |
| A. SAM CLI deploy with service role | Convenient single client. A deployer can need uploads, discovery and execution. The stack retains the service role. | Confirmation depends on the operator. Overwrites, unintended execution, bucket creation and rollback can incur costs. | Low setup, too much combined access for the initial developer. |
| B. SAM package then explicit CloudFormation calls by developer | Separates API steps and enables exact stack targeting. A developer who publishes and prepares still has write credentials. | Easier to inspect before execution. Mutable artifacts undermine review. Requires separate approval, rollback owner and storage controls. | Moderate effort, still needs a trusted release boundary. |
| C. Trusted release, developer preparation, supervised execution | Short separate sessions. One release, one stack. The operator exclusively controls execution and recovery. Restrict all other users of the persistent role. | Independent byte checks and a frozen release before creation. Manual approval before provisioning. Administrator budgets for validation, retention and cleanup. | Moderate coordination, no permanent pipeline, preferred for the first isolated deployment. |
| D. Dedicated pipeline identity | Short-lived job credentials can remove human AWS access. Isolate build, publish and execute jobs, repository permissions and service-role reuse. | Can enforce provenance, approval, audit and rollback. A compromised runner or workflow may bypass these. Pipeline and storage costs. | Strong future option after separate trust design, higher initial maintenance. |

[AWS SAM package](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-cli-command-reference-sam-package.html)
archives referenced paths, uploads artifacts and returns a rewritten template.
Review paths before packaging because they can point outside the source tree.
[SAM deploy](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-cli-command-reference-sam-deploy.html)
supports `--role-arn`, `--s3-bucket`, `--s3-prefix` and `--no-execute-changeset`.
The last option still creates a change set. It cannot enforce an approval boundary
against a caller able to omit the option. Avoid `--resolve-s3`, guided setup and
`--force-upload`. SAM can upload the template itself and requires bucket selection
or resolution above 51,200 bytes. Its matching-file behavior does not guarantee
conditional writes, fixed SHA-256 keys or these exact request names. The public
CLI references do not guarantee the precise existence probes or auxiliary calls
for an installed version. This policy targets explicit API inputs and **does
not support general SAM CLI package or deploy**.

## Future workflow and identity separation

Each step requires its own approval. No AWS step has been run.

1. **Developer, offline.** Supply a reviewed revision, fresh allowlisted build,
   source manifest, test evidence and proposed dev parameters. No developer-supplied
   binary or deployment configuration is authoritative.
2. **Independent trusted publisher.** Rebuild and inspect the manifest and ZIP.
   Package the SAM template by changing only `AssessmentFunction.Properties.CodeUri`
   from `build/runtime/` to the exact `s3://<bucket>/<prefix>code/<zip-sha256>.zip`.
   Use explicit single-object publication of the ZIP then the final JSON template.
   Record both digests and freeze further writes as described below. This is a
   proposed packaging procedure outside the developer grant.
3. **Sandbox administrator.** Verify the release independently before any transform
   can run. Review the entire request, stack inventory, service role, trust,
   isolation, combined permissions and authorization evidence. Select the approved
   inputs for a single short-lived preparation session. Prevent concurrent operators.
4. **Developer preparation identity.** Read and hash both existing objects against
   the independent release record. Check only the named stack. An access error
   does not prove absence. After administrator confirmation of absence, propose
   `ChangeSetType=CREATE`, explicit `RoleARN`, exact `TemplateURL`, derived
   `ChangeSetName`, `DisableValidation=false`, `OnStackFailure=ROLLBACK`,
   no stack tag edits, imports, nesting, notifications, macros beyond SAM,
   custom rollback triggers or capability acknowledgements. Use the parameter
   values below. Inspect all pages by stack and short change-set name, including
   status, execution status and changes. Hand off the returned full stack and
   change-set IDs and the complete request record. End preparation access.
5. **Independent administrator and infrastructure owner.** Match IDs, parameters,
   service role and actual request evidence. Retrieve both template stages for
   the specific change set after creation completes. Verify every generated
   resource, action, replacement, permission, validation result and digest.
   Record explicit approval bound to both full IDs, request, revision, hashes
   and validity window. A name alone can be reused. Any mismatch voids approval.
6. **Separately authorized sandbox operator under administrator supervision.**
   Recheck the same IDs, stack state, artifacts, freeze and rollback authority
   immediately before execution. Execute only that approved change set by ID.
   Monitor events and actual resources through stabilization or rollback.
   The administrator owns stale sets, recovery, removal of bootstrap access and
   completed artifacts. No execution grant is bundled with preparation.

CloudFormation uses its own execution role for resource operations. Verify that
only this role can pass the designated runtime role to `lambda.amazonaws.com`
within this workflow. Lambda's external role should allow only stream creation
and writes in the named log group. A **future invocation identity** requires
separate route-scoped authorization. A **frontend or signing intermediary**
needs a separate trust review and no deployment credentials. Keep all these
identities distinct from the developer and administrator.

## Permission matrix

The [CloudFormation service reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_cloudformation.html),
[S3 service reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_s3.html)
and [IAM service reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_iam.html)
map operations to actions, resources and condition keys. In the tables below
each action uses its indicated service prefix. Each proposed statement requires
`StringEquals` on [aws:RequestedRegion](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_condition-keys.html)
for `ap-south-1`. This limits endpoints. It cannot bound all downstream effects.
No grant uses `Resource: "*"` or an action wildcard.

| Symbol | Exact resource or value |
| --- | --- |
| S | `arn:aws:cloudformation:<region>:<account>:stack/<stack>/*` |
| N | `<stack>-<template-sha256>` |
| T | `arn:aws:cloudformation:<region>:aws:transform/Serverless-2016-10-31` |
| R | `arn:aws:iam::<account>:role/FogBridge-Dev-CloudFormationExecution` |
| J | `arn:aws:s3:::<bucket>/<prefix>templates/<template-sha256>.json` |
| Z | `arn:aws:s3:::<bucket>/<prefix>code/<zip-sha256>.zip` |
| U | `https://<bucket>.s3.<region>.amazonaws.com/<prefix>templates/<template-sha256>.json` |

| IAM action and official operation | Target and extra required conditions | Justification, dependencies and AWS evidence still needed |
| --- | --- | --- |
| `s3:GetObject` for [GetObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html) and [HeadObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadObject.html) | J and Z only. `s3:ResourceAccount` equals the sandbox account and `Bool aws:SecureTransport=true`. | Verify exact published bytes before submission. No version, ACL, tag, KMS or listing calls planned. Confirm owner, SSE-S3, regional TLS requests, bucket policy and which principal fetches the template and code. |
| `cloudformation:CreateChangeSet` for [CreateChangeSet](https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_CreateChangeSet.html) | S. Exact `StringEquals` on `cloudformation:ChangeSetName=N` and `cloudformation:TemplateUrl=U`, `ArnEquals` on `cloudformation:RoleArn=R`, `Bool cloudformation:DisableValidation=false`. | Prepare one reviewed input. Requires the role pass, transform authorization and template access. Verify initial ID matching, context, tagging and validation dependencies below. |
| `cloudformation:CreateChangeSet` for [SAM transform authorization](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/control-access-with-iam.html) | T only. Regional condition only on this separate check. | Allow the AWS-hosted transform. The guide gives this special ARN even though the action table lists stack and omits a transform resource type. Verify both checks, Analyzer findings and that T alone cannot authorize any stack. |
| `cloudformation:DescribeChangeSet` for [DescribeChangeSet](https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_DescribeChangeSet.html) | S and exact `cloudformation:ChangeSetName=N`. | Poll and inspect the prepared diff. No list dependency shown. Verify the condition for a short name with explicit stack and compare full-ID behavior. |
| `cloudformation:DescribeStacks` for [DescribeStacks](https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_DescribeStacks.html) | S only. | Check named stack identity, role and status including review state. May expose parameters and outputs. Verify named requests without `ListStacks`, denial of unqualified enumeration and absent-stack behavior. |
| `iam:PassRole` during [CreateChangeSet](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_use_passrole.html) | R only and exact `iam:PassedToService=cloudformation.amazonaws.com`. | Permission check inside the operation. Requires same account and CloudFormation trust. Confirm regional context on this indirect check. IAM is global and direct IAM requests use a different endpoint. No role lookup or assumption granted. |

### CloudFormation limits and exclusions

- The slash before the wildcard in S preserves the full name boundary while
  accommodating the unknown physical ID. It also matches future same-name
  incarnations. Reserve the name, check ownership and stop on any unexpected
  existing stack. A new change set creates a **REVIEW_IN_PROGRESS** stack
  record consuming quota. No application resources should be provisioned yet.
  For updates, require a new review, use the verified physical ID where possible
  and retire the initial grant. IAM here does not enforce CREATE versus UPDATE
  or IMPORT. Check auto-import separately.
- The ARN `arn:aws:cloudformation:<region>:<account>:changeSet/<name>/<id>`
  identifies a change set. The service reference uses **stack** for the change-set
  actions in this proposal. The separate `DescribeEvents` action supports both
  types. The guide emphasizes execute/delete for ChangeSetName, while the action
  rows also list create/describe. Prove actual context before relying on it.
- [TemplateUrl](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/security_iam_id-based-policy-examples.html)
  constrains the URL parameter. CloudFormation accepts inline bodies up to
  51,200 bytes or a URL to a template up to 1 MB. Even though the source is
  small, require U. Positive equality should fail with absent keys, inline
  body, previous template, alternate host, query, SSM document or different
  path. Verify normalization and missing-key behavior. It cannot inspect bytes,
  ZIP references, parameters or nested URLs. No `IfExists` fallback.
- The create operation also maps `TagResource` and `UntagResource`. Omit stack
  tag changes and both grants. Test whether omission works with SAM resource
  tags. `aws:RequestTag`, `aws:TagKeys` and `aws:ResourceTag` are available on
  the stack create-change-set row. Stack tags may be absent, mutable or copied.
  Template tags do not establish stack ownership. The `ResourceTypes` condition
  evaluates a declared list and the API disallows combining that parameter with
  capabilities. Do not assume transformed types are checked. No reliance on
  `ImportResourceTypes` or `StackPolicyUrl` to validate template contents.
- [Pre-deployment validation](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/validate-stack-deployments.html)
  may need resource reads and extra quota, Config, S3 and ECR checks. Verify
  the selected client sends explicit false, that AWS populates the Boolean
  context and which identity needs which checks. In particular, the guide
  lists `cloudwatch:GetMetricData`, `lambda:GetAccountSettings`,
  `servicequotas:GetServiceQuota`, `ec2:DescribeSecurityGroups` and
  `iam:GetAccountSummary` for quota checks. These are withheld. There is no
  Config recorder, S3 bucket or ECR repository in the stack. Do not infer an
  IAM action from a validation label such as `s3:ListBucketV2`. The S3
  reference maps ListObjectsV2 to `s3:ListBucket`. Missing evidence or skipped
  required checks block use. Do not disable validation to get past a denial.

| Withheld CloudFormation action | Resource and conditions supported by the service reference | Decision |
| --- | --- | --- |
| [GetTemplate](https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_GetTemplate.html) | Stack, resource tags. No ChangeSetName condition listed. | Operator retrieves Original and Processed for the full ID. Processed becomes available after creation. Avoid developer access to other stack templates. |
| DescribeStackEvents | Stack, resource tags | Operator diagnoses failures. Developer needs status only. |
| DescribeStackResources | Stack, resource tags | Operator checks physical IDs. Avoid additional discovery. |
| ListStackResources | Stack, resource tags | Operator can paginate inventory if needed. |
| ListChangeSets | Stack, resource tags | Developer already knows N. Operator inventories stale sets. |
| [DeleteChangeSet](https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_DeleteChangeSet.html) | Stack, ChangeSetName and resource tags | Administrator cleans up by verified ID. Avoid destructive access and name reuse during review. |
| GetTemplateSummary | Optional stack or stack set, TemplateUrl and resource tags | Unneeded. Standalone template requests lack a specific stack target and may require `*`. Use local inspection. |
| ValidateTemplate | No resource type, TemplateUrl supported. Would require `Resource: "*"`. | Omit. Use offline SAM lint and reviewed validation evidence. |
| [ExecuteChangeSet](https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_ExecuteChangeSet.html) | Stack, ChangeSetName and resource tags. Also maps tag and untag. | Separately approved operator only. Verify execution and rollback dependencies independently. |

Also exclude `CreateStack`, `UpdateStack`, `DeleteStack`, `ContinueUpdateRollback`,
`RollbackStack`, `SetStackPolicy` and `CancelUpdateStack`. None is a preparation
step. No direct gateway, Lambda, API invocation, IAM administration or STS grants.

## Artifact integrity and S3 decisions

The developer receives no bucket action. Object ARNs contain no region or
account, so check both the regional endpoint and owner context. Verify the
actual bucket location and ownership separately. Resolve `<prefix>` to
`fogbridge/dev/`, including the final slash. No prefix wildcard is needed.

| S3 permission considered | Scope and operation | Decision |
| --- | --- | --- |
| GetBucketLocation | Bucket, GetBucketLocation | Known, independently confirmed location required. No discovery. |
| ListBucket | Bucket, ListObjectsV2 or HeadBucket | No listing or existence discovery. A future list would need an approved slash-delimited `s3:prefix` filter. HeadBucket has no such prefix input. |
| GetObject | Object, GetObject or HeadObject | J and Z only. With no ListBucket a missing object can return 403 instead of 404. Stop on either. A successful HEAD cannot prove content. |
| PutObject | Object, PutObject and multiple multipart stages | Separate publisher only. A developer write could replace executable bytes after approval. |
| AbortMultipartUpload | Object, AbortMultipartUpload | No developer upload or abort. |
| ListMultipartUploadParts | Object, ListParts | No multipart resume. |
| ListBucketMultipartUploads | Bucket, ListMultipartUploads | No upload inventory. The action row does not list `s3:prefix`. |

Use a short, exclusive publishing window. Require TLS and
[conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)
with `If-None-Match: *` for new single PUTs. On conflict stop and independently
verify the existing bytes. An earlier HEAD followed by unconditional PUT races
other writers. Verify separate bucket-level protection against unconditional
writes, copies, deletes and other principals throughout review, execution and
rollback. Default [SSE-S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingServerSideEncryption.html)
needs no KMS grant or extra encryption-header condition here. Omit ACLs with
[bucket-owner-enforced ownership](https://docs.aws.amazon.com/AmazonS3/latest/userguide/about-object-ownership.html).
No bucket creation, public-access configuration, policy, ACL, deletion or lifecycle
permissions belong to the developer.

Use SHA-256 of the **final ZIP bytes** and of the **final packaged JSON bytes**.
The aggregate local runtime checksum covers a different representation.
Compare the extracted file list and each file against the reviewed build,
reject duplicate paths, links, path traversal and extras. Verify the packaged
template binds the correct bucket and ZIP key. Store the signed-off digest
record outside developer control. The administrator independently hashes actual
stored bytes before creation, at approval and immediately before execution.
Do not substitute an ETag, a developer's assertion or the key text for verification.

Content-addressed names are a convention. IAM here binds names, not content.
With reported versioning off, another writer can still substitute bytes between
checks or delete and recreate a key. Even a conditional first write cannot
authenticate the publisher. Block if exclusive control through the final read
cannot be proved. Reassess versioned, pinned releases or immutable publishing
separately if needed. The reported [seven-day multipart rule](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpu-abort-incomplete-mpu-lifecycle-config.html)
only covers incomplete uploads. The administrator must decide completed-object
retention, storage budget and cleanup. Preserve active and rollback releases
through the recovery window and verify references before any approved deletion.

## Role reuse and misuse review

[CloudFormation service roles](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-iam-servicerole.html)
remain associated with the stack. Once attached, the role cannot simply be
removed. Later authorized stack operators can exercise its permissions without
holding PassRole. Limit every operator and automation path, audit existing
associations, isolate this role from unrelated stacks and verify least privilege
for creation, stabilization, rollback and deletion. Never substitute an
administrator role. [AssociatedResourceArn](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_iam-condition-keys.html)
is a PassRole key, but the exact associated ARN during initial change-set
creation has not been established. Do not guess it. The role pass alone does
not bind a stack. Another CloudFormation allow could reuse it.

The controls below assume this is the only applicable developer grant. Absence
of an Allow here never revokes another policy.

| Threat | IAM contribution | Independent controls and residual risk |
| --- | --- | --- |
| Other stack, region, account, similarly named stack or rogue role | Exact account/name segment, region, R and passed service | Confirm account, ownership, path and trust. Same-name recreation and existing privileged associations remain dangerous. |
| Malicious template, alternate location, overwritten ZIP | U and read-only J/Z narrow direct access | Freeze and verify the trusted release. URL checks cannot prevent publisher compromise, an alternate embedded reference or a last-moment write by another identity. |
| Nested stacks, extra transforms, includes, custom resources or unexpected IAM | Only T explicitly permitted. No direct Lambda invoke or IAM mutation. | Inspect original **before** creation. [Macros](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/template-macros-overview.html) can run during processing and introduce resources. Reject dynamic references, extra transforms, nested or custom resources, implicit roles and extra capabilities. Review processed output again. |
| Unreviewed execution, cleanup, unrelated deletion or permission expansion | No execute, update, delete, tag or recovery grant | Block other operators, simultaneous changes and reused names. Review service-role policies, generated Lambda permissions, integrations, replacements and deletions. A privileged operator or role can still cause damage. |
| Parameter manipulation, import or false ownership tags | Exact name and URL cannot enforce parameter values or prove ownership | Compare recorded request and resulting change set. Reject unexpected types, tags, overrides, imports, preserved successes, notifications and changed rollback behavior. |
| Public routes, weakened authorization or live execution | No invocation or direct management grant | Inspect OpenAPI security per operation, integrations, source ARNs, function settings, ZIP and tests. Reject added routes, overrides, injected providers, secrets, layers, function URLs or live switches. |
| Historical predictor or data introduced | No template-content check in IAM | Match the runtime allowlist and all bytes. Reject datasets and predictors. Existing historical evidence and adapter modules are distinct from the predictor. |
| Retained bootstrap, stale review stacks and cost | Template-specific names reduce reach. The policy itself has no expiry. | Time-limit the session and remove grants, verify propagation, clear stale records and check quotas, throttles, budgets and alarms. Validation, storage, macro activity and service use may cost money. |

### Release acceptance and recovery

Future gates require approval even after IAM checks pass.

- Require `Environment=dev`, `DemoOrigin=""`, `EnableReservedConcurrency=false`
  and `LambdaExecutionRoleArn=arn:aws:iam::<account>:role/FogBridge-Dev-LambdaExecution`.
  Verify the source, processed template and actual resolved parameters. Expect
  only the API, generated auto-deploy `$default` stage, Lambda, two route
  invocation permissions and explicit log group. Verify only `GET /health`
  and `POST /v1/assessments` with `AWS_IAM`, intended CORS and throttles
  (rate 1, burst 2), `fogbridge-dev-assessment`, 256 MB, 10 seconds and
  `/aws/lambda/fogbridge-dev-assessment` with three-day retention. Require
  all 16 deterministic scenarios and 503 `LIVE_DISABLED` locally. Require
  separately authorized signed and denial checks after deployment.
- Freeze on failure. The administrator removes unused or failed change sets
  only after correlating IDs and confirming no execution. Check for remaining
  review stacks and quota consumption. Keep automatic rollback available.
  [Stack statuses](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/view-stack-events.html)
  distinguish `ROLLBACK_COMPLETE` after failed creation (only deletion possible)
  from `ROLLBACK_FAILED` or `DELETE_FAILED`. Inspect events, physical inventory
  and ownership, correct the cause and obtain exact recovery/deletion authority
  before retrying. Deletion can destroy logs. Check for orphans and never
  automatically retry with expanded access.
- For any later separately approved update retain the last known good artifacts,
  parameters and permissions. See [failure options](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/stack-failure-options.html)
  and [continuing update rollback](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-updating-stacks-continueupdaterollback.html).
  For `UPDATE_ROLLBACK_FAILED`, the recovery operator investigates and corrects
  the underlying failure before separately authorized continuation. Avoid
  skipping resources and reconcile drift before further changes.
- Follow the separate [gateway gates](gateway-policy.md#authorization-gates-for-a-future-administrator).
  Keep the developer out of bootstrap. Require isolation and a recovery operator
  throughout. On success freeze, verify physical API ID against `HttpApiId`
  and replace temporary authority with separately validated exact-ID steady
  access. Verify propagation and removal. Revoke temporary authority on
  failure too. Expiry during rollback requires separately reviewed recovery,
  never automatic wildcard renewal.

## Offline verification

Run locally from the repository root using synthetic values only. This
example uses Bash and the project's existing Python environment.

```bash
python -IBS tests/integration/deployment_policy.py \
  --region ap-south-1 --account 000000000000 --bucket example-dev-artifacts \
  --prefix fogbridge/dev/ --stack fogbridge-dev \
  --template-sha256 "$(printf 'a%.0s' {1..64})" --zip-sha256 "$(printf 'b%.0s' {1..64})"
python -m pytest tests/integration/test_sam_deployment_policy.py -q
```

The standard-library tool reads only the proposal, takes no arbitrary role,
requires explicit inputs and writes deterministic JSON to stdout. Do not save
private renderings in the checkout, logs or shared terminal history. The
account must be twelve ASCII digits. Only conservative shared-namespace
[bucket names](https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucketnamingrules.html)
without dots are supported for regional virtual-hosted HTTPS. Both digests
must be distinct 64-character lowercase hex strings. A different stack, prefix,
role path, region or unsupported bucket format requires fresh review.

The validator checks duplicate keys, structure, exact grants and conditions,
unresolved placeholders and the [6,144-character managed policy limit](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_iam-quotas.html)
excluding formatting whitespace. It cannot authenticate inputs, prove ownership,
compute the release digests, establish available policy slots or simulate effective IAM.

## Future AWS verification and go/no-go gates

**Unexecuted. Each stage requires independent authorization.**

1. **Administrative review.** Confirm identifiers, region, naming, trust,
   verified publisher, retention and recovery owners, operator separation,
   independent release record, budget and isolated sandbox. Verify all
   principal, group, resource, bucket, endpoint, session, boundary and
   organization policies. [IAM evaluation](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_evaluation-logic.html)
   can combine same-account resource and identity grants. Explicit denies win.
   SCPs and [permissions boundaries](https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies_boundaries.html)
   limit permissions without granting them. Check direct grants to users or
   role sessions that can bypass implicit boundary restrictions. Verify no
   alternate role, stack operator or publishing path defeats separation.
2. **Static AWS validation.** An authorized administrator would submit the
   exact privately rendered JSON to IAM Access Analyzer
   [ValidatePolicy](https://docs.aws.amazon.com/access-analyzer/latest/APIReference/API_ValidatePolicy.html)
   as `IDENTITY_POLICY`. Follow every nextToken. Preserve the policy hash,
   [findings](https://docs.aws.amazon.com/IAM/latest/UserGuide/access-analyzer-policy-validation.html)
   and reviewer dispositions privately. Block on errors, security warnings
   and unresolved warnings or suggestions. Resolve any transform/resource or
   condition mismatch before use. Repeat after every change. This cannot
   establish effective runtime permissions.
3. **Positive controls in an independently authorized disposable environment.**
   With equivalent isolated synthetic fixtures and separate cleanup authority,
   verify regional TLS reads and HEAD on J/Z, exact role pass within the
   approved request, CREATE with T and U, explicit false validation context,
   named stack status, named paginated change-set read and operator-only
   processed retrieval. Check review state and no provisioning. Confirm URL
   handling, stack ID matching, no need for tag edits, who reads each object,
   actual validation checks and all dependent permissions. Capture sanitized
   request IDs, authorization results, audit events including enabled object
   data events and resulting state. PassRole is checked within the calling
   operation. Do not expect a separate PassRole API event.
4. **Negative controls under the same separate authorization.** Change one
   variable at a time using harmless disposable targets. Require actual
   authorization denial for neighboring stack, region, account, owner,
   bucket, key, digest, missing/wrong role, Lambda role, wrong service,
   missing/wrong name, validation disabled, alternate URL, inline or previous
   template, unauthorized transform, unqualified listing, other template
   retrieval, writes, deletion, execution, rollback, IAM edits, invocation and
   direct service changes. Use a valid positive control for each comparison.
   Never risk deploying a public API or acting on unrelated resources. A
   syntax error, absent object or missing prerequisite is inconclusive.
   Separately demonstrate that the human gate rejects changed parameters,
   extra resources, tag spoofing and altered bytes even if IAM allows them.
5. **Release decision.** Any unexpected success, denial of an intended operation, unresolved
   context, missing isolation or unproven recovery blocks rollout. If validation
   needs excess permissions, move creation to the trusted operator for a new
   review. Do not widen the developer grant. Require distinct decisions for
   target attachment, preparation and execution. Recheck the core role, both
   gateway proposals, rollback tests and release freeze before execution.
   Local implementation and review materials alone clear none of these gates.
