# FogBridge simulation API with AWS SAM

[ADR-006](../docs/decisions.md#adr-006--aws-sam-for-serverless-infrastructure)
selects SAM for this project. [template.yaml](template.yaml) defines one API Gateway
HTTP API, one Python 3.12 Lambda function and its CloudWatch log group. The template
uses JSON-compatible YAML and long-form CloudFormation intrinsics so offline tests
can read it with Python's standard `json` module.

**Both routes require IAM in dev and demo.** The regional endpoint remains
internet reachable. An endpoint URL or an approved browser origin grants no
invocation rights. See the [dev execution policy review](gateway-policy.md)
for proposed permissions, limitations and deployment prerequisites.
The separate [developer preparation proposal](developer-deployment-policy.md)
covers artifact reads and change-set preparation only. AWS use remains blocked.
See [local release packaging](release-packaging.md) for the deterministic ZIP,
packaged SAM JSON, manifest, independent offline checks and publisher handoff.

| Route | Behavior |
| --- | --- |
| `GET /health` | Service liveness without dependency checks |
| `POST /v1/assessments` | Validates the request and runs one of 16 fictional scenarios. Valid live requests return HTTP 503 with `LIVE_DISABLED`. |

The two function events supply the integrations for the inline OpenAPI definition.
SAM generates the stage and route invocation permissions. The `$default` stage has
no URL prefix. The outputs are `ApiBaseUrl`, `HealthUrl`, `AssessmentUrl`,
`FunctionName`, `HttpApiId` and `LogGroupName`.

Both routes use HTTP API payload 2.0 and a 12-second integration timeout.
The x86_64 ZIP function has 256 MB of memory and a 10-second timeout. Lambda calls
`backend.adapters.handlers.http_api.handler` with two arguments. The handler
requires explicit server-side injection to run live providers. This stack has no
such entry point, provider secrets or live enablement parameter.

## Calling the deployed API

The [SAM HTTP API authorizer](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-property-httpapi-httpapiauth.html)
enables IAM and sets `AWS_IAM` as the unconditional default. Neither event
overrides it. A public demo would require a separate security and contract review.
An unsigned uptime probe, ordinary curl command or plain browser fetch will
fail even on health. Use an approved caller identity with
[`execute-api:Invoke`](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-access-control-iam.html)
only for the required [route ARNs](https://docs.aws.amazon.com/apigateway/latest/developerguide/arn-format-reference.html).
Keep the literal stage in IAM even though it is absent from the URL.

```text
arn:aws:execute-api:<region>:<account>:<api-id>/$default/GET/health
arn:aws:execute-api:<region>:<account>:<api-id>/$default/POST/v1/assessments
```

Use an SDK signer for service `execute-api` and the deployed region. Sign the
actual method, host, path and exact body bytes using
[Signature Version 4](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sigv-create-signed-request.html).
Use header signing because the handler rejects query parameters. Keep the
clock synchronized and include the session token for temporary credentials.
Never log authorization headers or tokens.

For a browser demo, prefer a trusted backend that authenticates the user,
authorizes each request and signs upstream. Direct browser calls require
separately reviewed federation, short-lived route-scoped sessions and a
browser-compatible signer. Never embed keys or tokens in frontend code,
assets or build variables. Never give clients either execution role.

### Browser preflight

The allowlist covers JSON `Content-Type`, `Authorization`, `X-Amz-Date`,
`X-Amz-Security-Token` and `X-Amz-Content-Sha256` for signers that send a
payload hash. Check any additional SDK headers before selecting a client.
Use explicit signing headers with browser credentials mode `omit`. Cookie
credentials remain disabled. Keep the exact origins below and the 300-second
preflight cache. CORS does not control non-browser callers.

[API Gateway answers unsigned OPTIONS](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-cors.html)
with the configured CORS rules. The `$default` **stage** has no catch-all
`$default` **route** to intercept preflight. There is no OPTIONS Lambda
integration or authorizer exemption on either business route. Revisit
preflight before adding a catch-all.

## Local checks

Run from the repository root with the project's Python 3.12 environment and
SAM CLI on PATH. Use an offline environment. Set `AWS_DEFAULT_REGION` externally
to the target sandbox region. The build uses the local Python interpreter.
No Docker, AWS profile or deployment permission is needed.

```bash
source .venv/bin/activate
python -IBS infra/package_runtime.py

(
  set -eu
  : "${AWS_DEFAULT_REGION:?Set the target region first}"
  isolated_home=$(mktemp -d)
  local_sam() {
    env -i PATH="$PATH" HOME="$isolated_home" \
      AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null BOTO_CONFIG=/dev/null \
      AWS_EC2_METADATA_DISABLED=true AWS_DEFAULT_REGION="$AWS_DEFAULT_REGION" \
      SAM_CLI_TELEMETRY=0 PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1 sam "$@"
  }
  local_sam --version
  local_sam validate --template-file infra/template.yaml --lint --region "$AWS_DEFAULT_REGION"
  local_sam build --template-file infra/template.yaml --build-dir .aws-sam/build --no-cached
)

FOGBRIDGE_VERIFY_SAM_BUILD=1 python -m pytest tests/integration/test_sam_template.py -q
python -m pytest tests/ -q
```

The temporary home isolates CLI state. The environment settings disable credential
discovery from the usual files and instance metadata, telemetry and pip index access.
Use network isolation separately when outbound traffic must be blocked.

1. [package_runtime.py](package_runtime.py) copies only [runtime-files.txt](runtime-files.txt)
   into `infra/build/runtime/`. Regenerate it after source changes and before every
   SAM build. The template's `CodeUri` is relative to `infra/`.
2. SAM writes `.aws-sam/build/template.yaml` and `.aws-sam/build/AssessmentFunction/`.
   Both build trees are ignored by Git. The runtime uses the standard library and
   system timezone data, so the builder's missing `requirements.txt` notice is expected.
3. The opt-in test compares the SAM artifact with the manifest and original bytes,
   then invokes the built handler in isolated local Python with socket access blocked.
   Ordinary pytest uses a disposable package and needs no SAM installation or build.
   The Docker check below also exercises `Asia/Kolkata` in the Lambda runtime.

## Docker verification (explicit opt-in)

Run from the repository root on Linux with Python 3.12, SAM CLI and a local
Docker Engine accessible on its default Unix socket. The daemon must support
Linux x86_64 containers and bind mounts from `/tmp`. Tested with Python 3.12.3,
SAM CLI 1.175.0 and Docker Engine 29.1.3. The verifier uses the standard library
and the project's own modules. Ordinary pytest and CI never start SAM or Docker.

```bash
source .venv/bin/activate
env -i PATH="$PATH" pytest tests/integration/test_sam_local.py -q
env -i PATH="$PATH" python3 -IBS infra/verify_local.py --docker --region us-east-1 --port 3100
```

The region above is an example for local template processing. The script builds
in a fresh temporary project using only the manifest sources, packaging script
and SAM template. It runs `sam validate --lint` and `sam build --no-cached`,
checks both file trees against all 31 source files byte for byte, then uses that
build's `.aws-sam/build/template.yaml` for both SAM commands. Existing checkout
builds and SAM configuration stay untouched.

SAM uses the official `public.ecr.aws/lambda/python:3.12-x86_64` base and
prepares `public.ecr.aws/lambda/python:3.12-rapid-x86_64` locally. With SAM
1.175.0, `--skip-pull-image` still permits obtaining a missing runtime.
For offline verification first confirm both tags with local `docker image inspect`
in an isolated environment and check loopback port 3100 is free. Skip Docker
if either image is missing or the port is occupied. The verifier prints the
running image and its local image ID. Tags can change over time.

### Isolation and expected results

Only PATH is inherited. The verifier uses a temporary home and Docker config,
disables AWS config and credential files, instance metadata, SAM telemetry and
pip index access, and directs SDK endpoints and nonlocal HTTP proxies to
loopback. No login or access keys are needed. Build and runtime commands pass
`Environment=dev` and a synthetic `LambdaExecutionRoleArn` with twelve zeroes
and role name `local-simulation`. No cloud resources are created or queried.
The handler receives no live service. The offline tests run the same events
with Python socket access blocked. SAM binds its ports and sets container DNS
to loopback. Docker's default bridge still exists, so this is not an egress
firewall or a packet capture.

1. `sam local invoke AssessmentFunction` runs 25 synthetic HTTP API v2 events.
   The verifier separates SAM diagnostics from the proxy response. A process
   error, missing response, runtime error document or malformed proxy fails
   the run even if SAM exits successfully.
2. `sam local start-api` serves on `127.0.0.1:3100`. The same warm container
   handles the 25 requests in both forward and reverse order. The verifier
   checks strict JSON, status, JSON content type, `Cache-Control: no-store`,
   the full passenger or error document against the offline handler, and
   repeatability allowing only the gateway request ID to vary.
3. Expect HTTP 200 for health and all 16 scenarios, 503 `LIVE_DISABLED` for
   valid live input, 400 for malformed JSON, duplicate keys and a prohibited
   override, 413 for 8,193 bytes, 415 for text/plain and 422 for an unknown
   scenario or incomplete live request. A successful run ends with
   `PASS: direct Lambda and repeated warm HTTP API checks, 16 scenarios each`.

### Manual HTTP session

Use this separate mode to inspect responses. It builds, checks Lambda health
and starts the API for up to five minutes. It does not run the verification
matrix. Wait for `Warm API ready`.

```bash
env -i PATH="$PATH" python3 -IBS infra/verify_local.py --docker --region us-east-1 --port 3100 --serve
```

These unsigned examples work on SAM Local only. Direct Lambda invocation
bypasses the gateway entirely. SAM Local does not prove signature checks
or IAM denial. In a second terminal, try the [simulation contract](../docs/api-contract.md#simulation).

```bash
curl -q --noproxy '*' -i http://127.0.0.1:3100/health
curl -q --noproxy '*' -i http://127.0.0.1:3100/v1/assessments \
  -H 'Content-Type: application/json' -H 'Origin: http://localhost:5173' \
  --data '{"mode":"simulation","scenario":"winter-disruption"}'
```

Health returns `{"status":"ok","service":"fogbridge","api_version":"v1"}`.
Winter disruption returns `VERIFICATION_REQUIRED`, a margin of −10 minutes
and `OPTIONS_FOUND`. Press Ctrl+C in the first terminal to stop early.
Both modes stop their own SAM process group and remove temporary logs and
builds. Fallback container removal checks the exact temporary `/var/task`
mount source. The Docker image cache is retained.

### Troubleshooting and limits

- If the port is occupied, select another available loopback port using
  `--port` and change the curl URLs. Leave the other listener running.
- For a Docker permission error, check local socket access. For a first-run
  timeout, check public image access and free disk space. The health invocation
  allows 420 seconds, subsequent invocations and API startup allow 60 seconds
  each, and HTTP operations have a 25-second socket timeout.
- SAM 1.175.0 reused one synthetic gateway request ID across warm requests.
  Direct events check distinct supplied IDs. Actual [API Gateway request
  IDs](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-logging-variables.html)
  are assigned by the gateway.
- Local OPTIONS returned 200 on both paths for both tested origins. Only the
  dev origin received an allow-origin header. The verifier checks all five
  allowed request headers, GET and POST, and the 300-second max age.
- This local run cannot validate cloud permissions, throttling, concurrency,
  gateway-generated errors, log delivery or production latency. Deployment
  requires a separate review and authorization.

## Configuration

| Parameter | Values and restrictions |
| --- | --- |
| `Environment` | `dev` (default) or `demo`. Use separate stacks for the two environments. |
| `DemoOrigin` | Empty by default. For `demo`, a CloudFormation rule requires the approved HTTPS origin. Use a lowercase DNS hostname with no explicit port, trailing slash, path, credentials, query, fragment or wildcard. Approval of the hostname is a human review step. |
| `LambdaExecutionRoleArn` | Required for deployment. Supply the administrator-approved role for that environment. There is no default. |
| `EnableReservedConcurrency` | String `false` by default, omitting the property. Set to `true` only after confirming quota for two reserved executions in the target region. |

The local checks above require no role value. If local tooling needs a syntactically
valid placeholder, generate one with `printf -v placeholder 'arn:%s:iam::%012d:role/%s' aws 0 local-simulation`
and append `--parameter-overrides "LambdaExecutionRoleArn=$placeholder"` to the local
build command. This placeholder grants no access and must never be used for deployment.

| Environment | Browser origin | Default per-route rate | Burst | Log retention |
| --- | --- | ---: | ---: | ---: |
| dev | `http://localhost:5173` | 1 request/s | 2 | 3 days |
| demo | `DemoOrigin` | 2 requests/s | 5 | 7 days |

Throttling is best effort. It does not cap total charges. With reservations omitted,
the function uses shared account concurrency. Check Free plan eligibility, regional
quotas, credits and budget alerts before exposing a demonstration endpoint.

## External IAM and lifecycle

An administrator must provide an execution role trusted by `lambda.amazonaws.com`.
The minimum runtime permissions are `logs:CreateLogStream` and `logs:PutLogEvents`
on streams in the selected function's log group only. Use this scope with the
partition, region, account and environment resolved by the administrator.

```text
arn:${AWS::Partition}:logs:${AWS::Region}:${AWS::AccountId}:log-group:/aws/lambda/fogbridge-${Environment}-assessment:log-stream:*
```

CloudFormation creates the group before the function using the same deterministic
name. The runtime needs no log group creation, database, application S3, secrets,
IAM administration or provider permissions. The template creates no roles.

Deployment remains outside these checks. It requires an authorized sandbox owner,
reviewed change set and generated permissions, private deployment artifact storage,
an approved CloudFormation execution role and narrowly scoped role passing.
Verify the signed client and approved demo origin before a demonstration.

The stack owns the API, function and log group. Deleting the stack removes those
resources. Replacing the log group also deletes the old group and its logs.
External roles and uploaded artifacts have separate lifecycles. The authorized
owner should remove the demo stack after use and review remaining artifact storage.

## Future sandbox acceptance checks

Run only after separate approval and provisioning. Pace requests below the
dev throttle, use synthetic data, and check both routes individually.

| Request | Expected deployed result |
| --- | --- |
| Unsigned, expired or tampered signature, or signed identity without route permission | Gateway denial (normally 403), no Lambda invocation and no application body. Check outside a browser too, since CORS can hide gateway errors. |
| Authorized signed GET | 200 with the health document above |
| Authorized signed POST with the winter disruption body above | 200 with the same simulation result as local |
| Authorized signed POST with a valid synthetic live request | 503 `LIVE_DISABLED` without provider calls |
| Unsigned OPTIONS with Origin, requested method and signing header names | Approved origin gets 2xx with matching CORS headers. An unapproved origin gets no matching allow-origin. Neither invokes Lambda. |

Verify both deployed route authorization types and check invocation metrics
or approved logs for unexpected calls. A 429, routing error or browser CORS
failure alone does not demonstrate IAM denial.
