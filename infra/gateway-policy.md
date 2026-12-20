# Dev API Gateway execution policy review

**Proposal only. Policy was NOT validated — manual review required before attachment.**
No policy resource is part of the SAM stack. These are two alternative versions
of one proposed customer-managed policy, `FogBridgeDevApiGatewayPolicy`, for
`FogBridge-Dev-CloudFormationExecution` only.

| Review document | Intended window |
| --- | --- |
| [Initial JSON](FogBridgeDevApiGatewayPolicy.initial.json) | First stack creation through completion or rollback, with explicit approval for the broader scope |
| [Steady JSON](FogBridgeDevApiGatewayPolicy.steady.json) | Replace the initial grants after confirming the physical API ID. Use for updates, rollback and deletion. |

Render outside the repository. Replace every `<region>` with the approved
sandbox region from configuration (`ap-south-1` for this review), including
inside encoded ARNs. Substitute the verified `HttpApiId` output for every
`<api-id>` in the steady version. These markers are not IAM variables.
Reject unresolved placeholders, unexpected regions or wildcard substitutions.
Check the rendered documents with IAM Access Analyzer and review the role's
combined permissions, trust and boundaries before any attachment. The
allowlists do not cancel grants from other policies. Never leave both versions
granting access. This review does not cover a demo stack.

## What SAM generates

Isolated `sam validate --debug` with SAM CLI 1.175.0 showed six resources.
The local build template still contains the SAM transform. Inspect its
translation separately from lint and build output.

- `FogBridgeHttpApi` becomes [AWS::ApiGatewayV2::Api](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-apigatewayv2-api.html).
  Its OpenAPI `Body` contains the two Lambda proxy integrations, CORS and
  tags. Each operation has only `AWS_IAM` in its security list, backed by
  `x-amazon-apigateway-authtype: awsSigv4`.
- `FogBridgeHttpApiApiGatewayDefaultStage` is the
  [generated stage](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-specification-generated-resources-httpapi.html)
  with `AutoDeploy: true`, throttles and direct tags. There is no separate
  deployment, route, integration, authorizer, domain or API mapping resource.
- The function, log group and two `AWS::Lambda::Permission` resources use
  the core execution policy. Verify add/remove permission coverage. SAM limits
  the gateway principal to this API and each method/path but uses a stage
  wildcard in the source ARNs. Review any new stage as a new exposure.
  Callers still need [route invocation permission](README.md#calling-the-deployed-api).

## Permission rationale

The [V2 management reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonapigatewaymanagementv2.html)
maps operations to `apigateway` verbs, sometimes several per operation.
[Management ARNs](https://docs.aws.amazon.com/apigateway/latest/developerguide/arn-format-reference.html)
omit the account ID and the HTTP wire prefix `/v2`. Every grant pins both
the ARN region and `aws:RequestedRegion`. Below, `ID` denotes the temporary
pattern or verified ID.

| Verb and resource | Reason and boundary |
| --- | --- |
| POST and PUT on `/apis` | Initial import only. ImportApi uses PUT and AWS also lists POST. Both require a present route authorization collection containing only `AWS_IAM`. Plain CreateApi without that context fails closed. |
| GET on `/apis/ID` and `/apis/ID/stages/$default` | Read back known resources, check stabilization and observe deletion. The import returns the ID. No regional list or export access. |
| PATCH on `/apis/ID` | Update API metadata and support target-side tag authorization. Initial PATCH and DELETE require the existing API name `fogbridge-dev`. |
| PUT on `/apis/ID` | Steady version only. Reimport the OpenAPI body for updates or rollback, with the same IAM-only check. |
| POST on `/apis/ID/stages` | Create the stage or restore it during rollback. The collection ARN cannot restrict the submitted stage name to `$default`. |
| PATCH on `/apis/ID/stages/$default` | Apply stage settings, throttles and tag changes. |
| DELETE on the API and its `$default` stage | Remove failed resources during rollback or delete the stack. Stage deletion and API deletion require separate grants. |
| GET, POST and DELETE on the two encoded tag targets | Read, assign and remove tags on the API and stage, including rollback. Confirm the evaluated resource and dependent permissions as described below. |

No IAM administration, role passing, S3, Lambda or `execute-api` actions
are included here. The proxy uses Lambda resource permissions and supplies
no integration credentials role. No REST APIs, domain names, VPC links,
API keys, arbitrary API descendants or blanket tag endpoints are granted.

## Limits to resolve before deployment

1. **Unknown ID.** The initial version follows the
   [AWS ten-character example](https://docs.aws.amazon.com/apigateway/latest/developerguide/security_iam_id-based-policy-examples.html)
   with ten single-character wildcards. This avoids a trailing star that
   also matches descendants. Confirm the ID shape. It is no ownership check.
   Import can create additional IAM-protected APIs. Reads, stage creation,
   default-stage changes or deletion and tag operations can affect other
   matching regional APIs, including WebSocket APIs. API names can collide.
   Require an isolated sandbox, controlled use of the role and a reviewed
   template. If that residual scope is unacceptable, block provisioning.
2. **Import and reimport.** The reference documents the request authorization
   collection for import. `Null` prevents an absent key satisfying
   `ForAllValues`. Confirm it is also populated for reimport. AWS lists
   additional POST and DELETE checks for reimport. The inline body owns the
   routes and integrations, so direct child management is deliberately omitted.
   Confirm the actual authorization targets for import, update and rollback.
   If required, review only the evidenced verbs on the exact API's
   `/routes`, `/integrations` collections or identified children. Keep IAM
   required for route writes. Do not grant `/apis/*` as a fallback.
3. **V2 tags.** The API carries OpenAPI tags and the stage has its own tags,
   including SAM's `httpapi:createdBy`. [V1 tag inheritance](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-tagging-supported-resources.html)
   provides no V2 guarantee. Request tags may be absent during import and
   existing tags may be missing during creation or cleanup. Neither policy
   relies on tag condition keys. The [V2 tags API](https://docs.aws.amazon.com/apigatewayv2/latest/api-reference/tags-resource-arn.html)
   documents GET, POST and DELETE. The ARN reference shows the encoded tag
   path under REST, and the V2 authorization table does not define a separate
   Tags resource. Treat the encoded paths as candidates. Verify encoding,
   target-side GET/PATCH, any additional PUT check and availability of the
   existing API name during tag changes. Remove unnecessary grants or revise
   denied targets narrowly after review. Never assume a tag-only boundary.

## Administrative prerequisites and recovery

- Confirm the externally managed `FogBridge-Dev-LambdaExecution` logging
  policy and CloudFormation core policy, including restricted passing of
  that Lambda role to Lambda and read-only access to deployment artifacts.
  The existing private SSE-S3 bucket and `fogbridge/dev/` prefix stay external.
- Separately authorize the developer's limited artifact writes, approved
  dev stack operations and passing only the CloudFormation execution role
  to CloudFormation. Restrict who can update the stack with that role.
  Review caller permissions independently. No deployment or invocation
  rights follow from these JSON files.
- Review the processed change set, generated permissions, quotas, budgets
  and rollback plan before any separately authorized sandbox run. Check
  [signed and denied requests](README.md#future-sandbox-acceptance-checks)
  after provisioning and after updates.
- Retain the correct execution permissions through rollback. Never roll back
  to a public definition. For replacement, review a new initial window
  while retaining exact old-ID cleanup rights until both lifecycles finish.
  On failure identify the denied action and resource, check for orphaned
  APIs, stages, Lambda permissions and logs, and review recovery before retry.
  Stack deletion removes the managed log group and its logs. External roles,
  policies and completed artifacts need separate review. Incomplete multipart
  cleanup does not expire completed artifacts.
