# Serverless passenger demo

Deploy the reviewed assessment stack first. Keep its release checkout clean and set `RELEASE_REPO` to that absolute path. Run commands from the separate integration root with Python 3.12, Node 22 and AWS CLI v2. The private account checklist supplies the proposed role names and approvals. Do not use developer credentials for publication, execution or signing.

## Local build

```bash
set -euo pipefail
umask 077
work=$(mktemp -d)
python3.12 -m venv "$work/venv"
source "$work/venv/bin/activate"
python -m pip install -r infra/demo/requirements.txt 'pytest>=8,<9'
(cd web && npm ci && npm run type-check && npm run lint && npm test)
python -m pytest tests/ -q
bash infra/demo/build.sh "$work/site"
sha256sum infra/demo/template.yaml "$work/site/site.zip"
```

Use Linux x86_64 and a clean web tree without environment files. Only the hosted build sets VITE_DEMO_OAC=true, VITE_RESEARCH_MODE=false and VITE_API_BASE_URL=/api. The ZIP includes the three host modules, passenger index and hashed assets, and Linux dependencies. Keep both builds private. Independently rebuild and compare the ZIP and template before approving either digest.

## Assessment commands

Use the approved commit, account, region, bucket and independently recorded reviewed manifest digest from the private release process. Export `APPROVED_COMMIT SANDBOX_ACCOUNT AWS_REGION ARTIFACT_BUCKET TRUSTED_MANIFEST_SHA256 RELEASE_DIR RELEASE_REPO POLICY_DIR`. POLICY_DIR holds the rendered release policies. Run each command in the indicated role session. No flags means offline verification only.

```bash
python -m infra.ship publish
python -m infra.ship before-publish --read --profile "$REVIEW" > "$work/publication.json"
python -m infra.ship publish --apply --profile "$PUBLISH" --report "$work/publication.json"
# End publisher access and switch the prefix to frozen before continuing.
python -m infra.ship verify --read --profile "$REVIEW"
python -m infra.ship before-prepare --read --profile "$REVIEW" > "$work/preparation.json"
python -m infra.ship prepare --apply --profile "$PREP" --report "$work/preparation.json"
# Export STACK_ID and CHANGE_SET_ID from the returned full StackName and ChangeSetName.
python -m infra.ship inspect --read --profile "$REVIEW" > "$work/inspection.json"
python -m infra.ship execute --apply --profile "$EXEC" --report "$work/inspection.json"
python -m infra.ship monitor --read --profile "$REVIEW"
# Verify HttpApiId against physical inventory and complete the steady transition.
python -m infra.ship smoke --read --profile "$SMOKE"
```

**Do not paste the sequence as a single script.** Before every apply, the supervisor must independently check the preceding successful report and the matching protected release scope. Export a fresh `APPROVED_REPORT_SHA256` from their protected approval. The tool rejects reports older than ten minutes. The digest cannot authenticate its own author. Require exclusive operator access, no other writers and no reuse of names. Stop on a conflict or partial upload. Never automatically retry.

Wait for CREATE_COMPLETE and AVAILABLE on the change set. Confirm validation, rollback, role, parameters, original template, processed code, integrations, invocation permissions, log retention and all six additions. Keep the isolated initial Gateway grant active through rollback. Repeat inspection and obtain fresh authorization immediately before execution. End execution access after submission. Check events on failure. Export verified HTTP_API_ID before smoke testing. The smoke command invokes both routes with and without SigV4. Check metrics separately for absence of unauthorized Lambda calls.

## Host commands

Use separate host identities. Export `SITE_ZIP SITE_SHA256 SITE_TEMPLATE_SHA256 APPROVED_REGION APPROVED_BUCKET HTTP_API_ID DOMAIN_PREFIX` with independently checked values. Use a unique available Cognito prefix. Each host command takes HOST_PROFILE from the current operator. Every mutation also requires APPROVED_HOST_ACTION equal to that specific stage. Verify role trust, change-set inputs, approvals, budget and rollback before each operation.

```bash
bash infra/demo/host.sh publish
bash infra/demo/host.sh publish --apply
# Freeze the host key and end publication access.
bash infra/demo/host.sh verify --read
bash infra/demo/host.sh prepare --apply
# Set HOST_STACK_ID and HOST_CHANGE_ID to the full IDs returned by prepare.
bash infra/demo/host.sh inspect --read
bash infra/demo/host.sh verify --read
# Obtain APPROVED_HOST_STACK_ID and APPROVED_HOST_CHANGE_ID independently after review.
bash infra/demo/host.sh execute --apply
aws --profile "$HOST_REVIEW" --region "$AWS_REGION" cloudformation wait stack-create-complete --stack-name "$HOST_STACK_ID"
aws --profile "$HOST_REVIEW" --region "$AWS_REGION" cloudformation describe-stacks --stack-name "$HOST_STACK_ID" --query 'Stacks[0].Outputs'
```

The first stack pass responds with 503. Confirm the generated distribution hostname in CloudFront and export that exact hostname as APPROVED_SITE_DOMAIN. Run `bash infra/demo/host.sh activate --apply` in the preparation role, then repeat inspect, verify and execute with the **new** change-set ID and a new approval. Use `aws --profile "$HOST_REVIEW" --region "$AWS_REGION" cloudformation wait stack-update-complete --stack-name "$HOST_STACK_ID"`. The second pass registers the exact HTTPS callback at /oauth2/callback and logout at /signed-out. No purchased domain or additional API Gateway is needed.

Use the Cognito console to create invitation-only opaque judge accounts and add them to fogbridge-judges. Share temporary passwords out of band. Verify sign-in, denied nonmember, logout, both API routes and direct origin denial. The managed login session and app cookie are separate. A removed judge's issued ID token may work until its 20-minute expiry. Traffic limits apply per warm instance, with the existing Gateway throttle across instances. Neither limits total spend.

## Recovery

Halt traffic first. Preserve events and logs. CREATE uses automatic rollback. Keep permission coverage through stabilization. For an unexecuted set use a separately authorized recovery session and the exact IDs. For a completed bad first deployment remove the host before the backend. Review and separately authorize each applicable command. Never skip resources, auto-renew bootstrap, or delete the approved rollback artifacts.

```bash
recover() {
  [[ ${1:-} == --apply && ${2:-} == "${APPROVED_RECOVERY_ACTION:?}" ]] || return 2
  shift
  aws --profile "${RECOVERY:?}" --region "$AWS_REGION" cloudformation "$@"
}
recover --apply delete-change-set --stack-name "$STACK_ID" --change-set-name "$CHANGE_SET_ID"
# Only after resolving the cause of UPDATE_ROLLBACK_FAILED
recover --apply continue-update-rollback --stack-name "$HOST_STACK_ID"
# Approved teardown only. This removes the distribution, judge directory and managed logs.
recover --apply delete-stack --stack-name "$HOST_STACK_ID"
aws --profile "$RECOVERY" --region "$AWS_REGION" cloudformation wait stack-delete-complete --stack-name "$HOST_STACK_ID"
recover --apply delete-stack --stack-name "$STACK_ID"
aws --profile "$RECOVERY" --region "$AWS_REGION" cloudformation wait stack-delete-complete --stack-name "$STACK_ID"
```

Inspect orphaned resources and revoke temporary access. Remove obsolete role grants and completed objects only after checking references and retention. A failed update to a previously successful site requires a reviewed UPDATE with the last approved package. Keep IAM and the artifact freeze intact.
