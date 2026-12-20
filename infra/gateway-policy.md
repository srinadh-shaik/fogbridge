# Dev API Gateway execution policy review

**Policy was NOT validated — manual review required before attachment.**
These are offline proposals for one external `FogBridgeDevApiGatewayPolicy`
on `FogBridge-Dev-CloudFormationExecution`. Neither document belongs in SAM.
Scope is dev in `ap-south-1` only. No developer, invocation or deployment
permission is approved here.

**Recommendation** — Use one administrator-controlled, time-limited initial
operation in an isolated sandbox. Require an inventory free of unrelated
HTTP and WebSocket APIs in the target account and region, exclusive control
over API creation and stack/role use, a reviewed processed template, and
a recovery operator available throughout. If isolation or the authorization
tests below cannot be established, block this design. Exact API-ID isolation
is unavailable for this single-pass creation with a service-generated ID.

| Proposal | Intended use | Deliberate limits |
| --- | --- | --- |
| [Initial JSON](FogBridgeDevApiGatewayPolicy.initial.json) | Import, create a tagged stage, read back and roll back within an approved UTC interval | No API or stage PATCH, individual API PUT, standalone tag endpoints or regional listings |
| [Steady JSON](FogBridgeDevApiGatewayPolicy.steady.json) | Replace initial after verified success. Read, reimport, adjust the existing stage, reverse in-place changes and delete | One API ID and its literal `$default` stage. No API or stage creation, API PATCH, standalone tag endpoints or replacement |

## Why the initial grant remains sensitive

The [AWS example](https://docs.aws.amazon.com/apigateway/latest/developerguide/security_iam_id-based-policy-examples.html)
uses ten `?` wildcards to narrow an API path. Each matches one character.
It does not establish ownership, protocol or uniqueness. The
[management ARN reference](https://docs.aws.amazon.com/apigateway/latest/developerguide/arn-format-reference.html)
shares `/apis` between HTTP and WebSocket APIs. The ARN omits the account
field and the HTTP wire prefix `/v2`. Verify the account independently.

| Exposure at the parent checkpoint | Refinement and remaining risk during bootstrap |
| --- | --- |
| Regional API and default-stage reads for matching IDs | Require three direct resource tags on each resource. Matching or copied tags still expose reads. Missing tags can block stabilization. |
| Stage creation under any matching API | Require the three request tags. A requester can supply them under an unrelated parent and choose another stage name. Extra tag keys remain possible. A new stage can expose existing routes. |
| Default-stage modification and deletion | Remove PATCH. DELETE still reaches any matching directly tagged default stage. Delete and recreate may effectively change a stage. |
| Nested tag reads, writes and removals across matching IDs | Remove all speculative tag paths from both proposals. Creation still sets tags. Body changes may change API tags, and target verbs can participate in tagging checks. |
| API PATCH and DELETE gated only by name | Remove PATCH. Require both existing name and direct tags for initial API deletion. Names and tags can collide. API deletion affects the whole API, including other stages and children. |
| Additional API imports | Limit the time and require IAM-only request context. The collection grant cannot enforce one creation, a particular title, exactly two routes, or the intended integrations. POST also overlaps CreateApi. |

### Provisioning options

| Approach | Least privilege and exposure | Fit with current SAM and automatic rollback | Complexity, human effort and hackathon fit |
| --- | --- | --- | --- |
| Restrictive conditions alone in a shared region | Tags, name and time reduce exposure. Parent of a new stage remains uncontrolled. | Single pass, but absent context can strand rollback | Low effort, unacceptable shared-resource risk |
| One administrator runs the existing stack once | Controls who initiates creation. The service role retains the same reach. | Single pass with the same rollback limits | Low effort, useful only with isolation. Do not give the stack an administrator role. |
| Create API first, then authorize the exact ID before adding a stage | Strong stage isolation. First pass still needs API read and cleanup. | Requires a separately approved template/ownership change and coordinated rollback across two operations. There is no reliable IAM handoff between resources of the current transform. | More review and manual coordination. Preferred alternative if an isolated sandbox is unavailable. |
| Isolated sandbox, temporary grants and administrator supervision | Limits other targets operationally. Exact ID after handoff. Extra imports remain possible during the window. | Preserves SAM and permits conditional automatic cleanup within the window | Moderate operator effort. Recommended for this hackathon if all gates pass. |
| Separately managed API and stage, application supplied a verified ID | Removes API bootstrap from the application role, transfers risk to the platform owner | Separate architecture approval for OpenAPI ownership, integrations, Lambda permissions, outputs, drift and two independent lifecycles | Highest ongoing coordination, poor fit for this phase |

## What CloudFormation might call

[SAM generated resources](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-specification-generated-resources-httpapi.html)
and [HTTP API tags](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-resource-httpapi.html)
explain the prior local SAM CLI 1.175.0 translation. Verify the actual
processed template before any authorized operation.

- `FogBridgeHttpApi` becomes an [Api](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-apigatewayv2-api.html)
  with an inline OpenAPI `Body`, CORS, tags and two Lambda proxy operations.
  Require only `AWS_IAM` with SigV4 on `GET /health` and `POST /v1/assessments`.
  No separate route, authorizer, integration or deployment resource is intended.
- `FogBridgeHttpApiApiGatewayDefaultStage` is the generated [Stage](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-apigatewayv2-stage.html)
  with auto-deploy, throttles and direct tags. Expect SAM's `httpapi:createdBy`
  alongside the application tags. Stage name and API ID changes require replacement.
- The function, log group and two Lambda invocation permissions are covered
  separately. The generated Lambda source ARNs allow the method and path
  across stages of the API. Review any extra stage as an exposure even with
  [caller IAM protection](README.md#calling-the-deployed-api).

The [public regional schema index](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/resource-type-schemas.html)
links the Mumbai archive. The documentation browser could not read the ZIP.
For reproducibility, the installed SAM CLI 1.175.0 cfn-lint snapshot maps
`providers/ap-south-1.json` to the following files under
`cfnlint/data/schemas/resources/`. Recheck the current regional schemas
before approval. Handler lists span multiple configurations and do not
establish which authorization targets a specific request uses.

| Schema snapshot | Create | Read / list | Update | Delete | Tagging metadata |
| --- | --- | --- | --- | --- | --- |
| Api `dc4ae064d6ce6511.json` | POST, PUT | GET | PATCH, GET, PUT, POST, DELETE | GET, DELETE | GET, PUT, PATCH, DELETE |
| Stage `7ad209d7d756607a.json` | POST, TagResource | GET | PATCH, POST, DELETE, TagResource, UntagResource | DELETE | POST, TagResource, UntagResource |

Both snapshots advertise tagging on creation. The Api handlers also list
S3 object reads. This API uses inline `Body`, so no new S3 grant is proposed.
Stage schema labels such as `apigateway:TagResource` are not standalone
actions in the V2 action table. Do not copy those labels into IAM.

## Action, resource and condition matrix

Use the [V2 Service Authorization Reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_apigatewayv2.html)
for operation mappings, action/resource rows and condition descriptions.
A verb means `apigateway:<verb>`. Prefix each path below with
`arn:aws:apigateway:<region>::`. ID is `??????????` initially and the
verified literal ID in steady state. The resource column gives the proposed
authorization target. AWS lists multiple verbs for some operations without
specifying every secondary target or when each check runs.

Every grant uses `StringEquals` on `aws:RequestedRegion` and the same ARN
region. Every initial grant also requires `DateGreaterThanEquals` at the start
and `DateLessThan` at the end on `aws:CurrentTime`. These
[global keys](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_condition-keys.html)
constrain the endpoint and request time. They do not identify a stack.
“Tags” below means all of `Project=FogBridge`, `Environment=dev` and
`ManagedBy=SAM` with positive string equality.

| Operation | Proposed verb and ARN path | Additional conditions and purpose | Other mapped permissions or limits |
| --- | --- | --- | --- |
| [ImportApi](https://docs.aws.amazon.com/apigatewayv2/latest/api-reference/apis.html) | PUT and POST `/apis` | Initial only. Require request route collection. | Wire PUT. POST is also mapped, placement to verify. PassRole caveat below. No separate intent to allow CreateApi. |
| [GetApi](https://docs.aws.amazon.com/apigatewayv2/latest/api-reference/apis-apiid.html) | GET `/apis/ID` | Initial read and failed-create cleanup require resource tags. Exact steady read for update, rollback and deletion. | GET only. No list or export. |
| DeleteApi | DELETE `/apis/ID` | Initial rollback requires resource tags and `apigateway:Resource/ApiName=fogbridge-dev`. Steady stack deletion uses exact ID. | DELETE only. Keep reads for stabilization. |
| ReimportApi | PUT `/apis/ID` | Steady body update and update rollback. Require existing **and** incoming IAM-only collections. Incoming context remains unconfirmed. | Also maps POST, DELETE and PassRole. No guessed child grants. Exact API DELETE already permits actual deletion. |
| UpdateApi | PATCH `/apis/ID` withheld | No separate metadata changes planned. Existing name and request name apply to UpdateApi. | Also maps PassRole. Review if the provider calls it. |
| [CreateStage](https://docs.aws.amazon.com/apigatewayv2/latest/api-reference/apis-apiid-stages.html) | POST `/apis/ID/stages` | Initial only, require request tags. No supported stage-name constraint for this operation was found. | Also maps PUT. No PUT on Stages in the action table. Verify the secondary target before proposing anything. |
| [GetStage](https://docs.aws.amazon.com/apigatewayv2/latest/api-reference/apis-apiid-stages-stagename.html) | GET `/apis/ID/stages/$default` | Initial resource tags. Exact steady read for update, rollback and deletion. | GET only. No list. |
| UpdateStage | PATCH `/apis/ID/stages/$default` | Steady in-place settings and reversal. | PATCH only. Can change more than throttles, including logging and auto-deploy. |
| DeleteStage | DELETE `/apis/ID/stages/$default` | Initial rollback with resource tags. Exact steady stack deletion. | DELETE only. No steady recreation. |

The service reference associates `iam:PassRole` to `apigateway.amazonaws.com`
with CreateApi, ImportApi, ReimportApi and UpdateApi. No integration
credentials role is specified here. Verify the Lambda resource permission
path works without it. A denial blocks the design. Neither proposal grants
IAM actions, role passing, invocation, REST management or another service.

### Which context is documented

- `apigateway:Request/RouteAuthorizationType` is documented for CreateRoute
  and UpdateRoute and as a collection during import. The **resource** key
  `apigateway:Resource/RouteAuthorizationType` covers UpdateRoute, DeleteRoute
  and a collection during reimport. The latter describes existing routes.
  It cannot establish the safety of incoming routes. AWS lists both keys
  for PUT on Api, but does not explicitly promise the request collection
  during ReimportApi. Keep both checks as a fail-closed proposal. If the
  request key is absent, body updates and rollback may fail. Block those
  operations pending evidence or a separately reviewed design.
- Each collection must pass `ForAllValues:StringEquals` against only
  `AWS_IAM` plus `Null: "false"` on the same key.
  [Set semantics](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_condition-single-vs-multi-valued-context-keys.html)
  let a missing or null dataset satisfy the universal test alone.
  The presence check is essential. A reported mix of IAM and NONE, JWT or
  CUSTOM fails the all-values test. Neither check proves every route was
  represented. No `IfExists` or any-match substitution.
- `apigateway:Request/ApiName` covers CreateApi and UpdateApi. Do not
  assume it for import. `apigateway:Resource/ApiName` covers UpdateApi
  and DeleteApi, with no documented GetApi or stage guarantee.
  `apigateway:Request/StageName` covers CreateDeployment only.
- The POST Stages row lists `aws:RequestTag/<key>` and `aws:TagKeys`.
  Api and Stage GET and DELETE support `aws:ResourceTag/<key>`.
  Require direct tags, never an inherited parent tag. AWS documents
  [inheritance for V1](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-tagging-supported-resources.html).
  Import uses an OpenAPI body. Do not assume request tags on import, or
  immediate tag visibility for reads and cleanup. Missing required tags
  prevent these statements granting access. Verify any generated system
  tags and key casing before considering a tag-key allowlist.

### Standalone tags withheld in both versions

The [V2 tags API](https://docs.aws.amazon.com/apigatewayv2/latest/api-reference/tags-resource-arn.html)
specifies the HTTP path `/v2/tags/{resource-arn}`. The ARN reference shows
`/tags/{url-encoded-resource-arn}` in its REST section. The V2 resource table
has no distinct Tags type. These sources do not settle encoded versus
decoded IAM matching or which checks apply directly to the tagged target.
Wire encoding alone cannot answer this question.

| Operation | Wire verb | V2 mapped IAM verbs | Potential need |
| --- | --- | --- | --- |
| GetTags | GET | GET | Read, stabilization, drift or cleanup |
| TagResource | POST | PATCH, POST, PUT | Creation, tag updates or rollback |
| UntagResource | DELETE | DELETE, PATCH | Tag removal or rollback |

Possible targets to distinguish are the direct API or stage ARN and
`arn:aws:apigateway:<region>::/tags/<nested-arn>`, where the nested ARN
is that same **exact** target. No V2-specific condition or secondary ARN
binding is assumed for this path. If tags require a separate call, creation
or updates could fail. Do not add broad `/tags/*` or `/apis/*` grants.

## Offline rendering and checks

From the repository root, use the standard-library
[review utility](../tests/integration/gateway_policy.py). Supply the approved
region explicitly, a reviewed UTC interval in `YYYY-MM-DDTHH:MM:SSZ` for
initial, or a verified stack output for steady. Run each phase independently.

```bash
python -IBS tests/integration/gateway_policy.py initial --region "$AWS_DEFAULT_REGION" \
  --start "$BOOTSTRAP_START" --end "$BOOTSTRAP_END"
python -IBS tests/integration/gateway_policy.py steady --region "$AWS_DEFAULT_REGION" \
  --api-id "$HTTP_API_ID"
python -m pytest tests/integration/test_sam_gateway_policy.py tests/integration/test_sam_template.py -q
```

Only stdout receives the rendered JSON. Save any copies outside the checkout.
The tool pins the reviewed statements and rejects duplicate keys, unexpected
conditions, invalid substitutions and unresolved markers. Ten lowercase ASCII
letters or digits is a conservative local ID constraint. Stop and review if
the actual ID differs in shape. Syntax cannot confirm ownership. The tool
checks interval ordering, without consulting a clock or choosing its length.
Use the shortest approved interval that covers creation and rollback.

The tests check document structure, mutation rejection and SAM route
configuration. They do not evaluate IAM, supply missing context or demonstrate
that the CloudFormation provider can complete an operation.

## Authorization gates for a future administrator

All steps below require separate approval. No account action is part of
this review.

1. **Review both rendered documents.** Use IAM Access Analyzer
   [ValidatePolicy](https://docs.aws.amazon.com/access-analyzer/latest/APIReference/API_ValidatePolicy.html)
   with `policyType=IDENTITY_POLICY`. Review every page of
   [findings](https://docs.aws.amazon.com/IAM/latest/UserGuide/access-analyzer-policy-validation.html).
   Block on errors or security warnings. Resolve or record the disposition
   of warnings and suggestions. Preserve the reviewed JSON and results.
   Repeat after changes and with the actual ID before steady attachment.
   Static checks cannot verify provider calls, context or effective access.
2. **Check combined authority.** Verify trust, boundaries, organizational
   controls, all grants and every principal able to operate the stack or use
   the role. An allowlist does not revoke other grants. A
   [CloudFormation service role](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-iam-servicerole.html)
   persists with the stack. Stack operators may use it indirectly without
   passing it again. Keep developers out of bootstrap. Separately verify
   the existing core policy, including Lambda permission add/remove,
   log management, private artifact reads under `fogbridge/dev/` and
   passing only `FogBridge-Dev-LambdaExecution` to Lambda. Confirm the
   external runtime logging policy. Developer permissions require separate design.
3. **Test with disposable resources under separate authorization.** Use an
   isolated test account and an equivalent constrained role, synthetic
   definitions and no sensitive integrations. Record the processed template,
   provider events, denied action and ARN where available, and management
   audit evidence. Distinguish authorization denial from invalid requests.
   Compare valid IAM-only imports with omitted, mixed and non-IAM security.
   Test reimport in both directions against known existing route types.
   Never expose the real application during a negative test. Verify POST,
   PUT and DELETE dependencies, including possible checks against child
   collections. Keep an independent cleanup path. An unexplained denial
   or unsafe success blocks rollout.
4. **Test tags separately.** Start with no tag-path grants. Observe API
   import and tagged Stage creation, reads before and after tag visibility,
   missing/wrong tags and cleanup. For any required GetTags, TagResource
   or UntagResource check, hold other permissions fixed and compare
   direct-target-only, exact percent-encoded nested ARN and exact decoded
   nested ARN one at a time on disposable API and stage IDs. Test the
   literal `$default` and its encoded form in the respective paths.
   Vary only one mapped secondary verb at a time, including target PATCH
   or additional PUT if evidenced. Use a harmless test tag. Verify resulting
   state and repeat against a second disposable ID as a negative control.
   Require a working positive control before interpreting denials. Never
   infer IAM matching from a logged URL or grant all variants by default.
5. **Prove lifecycle behavior.** Exercise failure after API import and after
   stage creation, interrupted tagging, rollback before and across expiry,
   in-place body and throttle updates, update rollback and full deletion.
   Verify steady denial for unrelated IDs, extra stages and new APIs.
   Check actual route types and [signed and denied calls](README.md#future-sandbox-acceptance-checks)
   after creation, updates and rollback. No cloud behavior is verified yet.

## Handoff and recovery

- **Failed creation.** Keep the initial window available through rollback.
  Expect stage then API cleanup. A missing tag, mismatched title, unknown
  ID shape, secondary authorization failure or expiry can leave orphans.
  Freeze retries, correlate physical IDs with stack events and inventory,
  and inspect stages, APIs, Lambda permissions and logs. If ownership is
  uncertain, stop. Have an administrator separately approve only the
  exact-ID recovery actions needed, then reconcile stack and inventory.
  Never extend wildcard access automatically.
- **Success.** Freeze operations at CREATE_COMPLETE. Match `HttpApiId` to
  the physical resource for `FogBridgeHttpApi`, account, region, protocol,
  title, stage, tags, routes and integrations. Check for extra resources.
  Validate the exact-ID version and replace the initial version without
  additive attachment. Keep the freeze through IAM propagation and verify
  bootstrap access is gone before resuming. Revoke unused bootstrap access
  even after failure.
- **Updates and rollback.** Keep steady access through stabilization.
  Review both forward and last-known-good bodies for IAM-only routes.
  Refuse replacement, tag edits, stage recreation or other unsupported
  changes without fresh review. If reversal requires recreation, separate
  the exact old-ID recovery plan from any new bootstrap. Never roll back
  to a public definition or bypass missing authorization context.
- **Deletion.** Retain exact stage and API reads and deletes until completion.
  DELETE is destructive throughout steady access, so restrict stack operators
  and remove obsolete grants after confirming cleanup. Check the managed
  log group and its logs were removed. External roles, policies and completed
  artifacts have independent lifecycles.
