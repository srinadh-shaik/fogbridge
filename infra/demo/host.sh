#!/usr/bin/env bash
# Serverless host only. All operations require a separate reviewed hosting release.
set -euo pipefail
umask 077
stage=${1:?publish | verify | prepare | activate | inspect | execute}
flag=${2:---dry-run}
[[ $# -le 2 ]]
: "${SANDBOX_ACCOUNT:?}" "${AWS_REGION:?}" "${ARTIFACT_BUCKET:?}" "${HTTP_API_ID:?}"
: "${SITE_ZIP:?}" "${SITE_SHA256:?}" "${SITE_TEMPLATE_SHA256:?}" "${DOMAIN_PREFIX:?}"
export AWS_PAGER="" AWS_IGNORE_CONFIGURED_ENDPOINT_URLS=true AWS_MAX_ATTEMPTS=1
template="$(dirname "$0")/template.yaml"
stack=fogbridge-dev-host
key="fogbridge/host/$SITE_SHA256.zip"
[[ $SANDBOX_ACCOUNT =~ ^[0-9]{12}$ && $SITE_SHA256 =~ ^[0-9a-f]{64}$ && $SITE_TEMPLATE_SHA256 =~ ^[0-9a-f]{64}$ ]]
[[ $HTTP_API_ID =~ ^[a-z0-9]{10}$ && $DOMAIN_PREFIX =~ ^[a-z0-9][a-z0-9-]{2,60}[a-z0-9]$ ]]
[[ $AWS_REGION == "${APPROVED_REGION:?}" && $ARTIFACT_BUCKET == "${APPROVED_BUCKET:?}" ]]
[[ $(sha256sum "$SITE_ZIP" | cut -d' ' -f1) == "$SITE_SHA256" ]]
[[ $(sha256sum "$template" | cut -d' ' -f1) == "$SITE_TEMPLATE_SHA256" ]]
case "$stage" in
  publish) role=HostPublisher ;;
  verify|inspect) role=HostReviewer ;;
  prepare|activate) role=HostPreparer ;;
  execute) role=HostExecutor ;;
  *) exit 2 ;;
esac
if [[ $flag == --dry-run ]]; then
  printf 'Offline plan %s for %s in %s with %s and %s\n' "$stage" "$stack" "$AWS_REGION" "$key" "$role"
  exit 0
fi
if [[ $role == HostReviewer ]]; then
  [[ $flag == --read ]]
else
  [[ $flag == --apply && ${APPROVED_HOST_ACTION:?} == "$stage" ]]
fi
cloud() { aws --profile "${HOST_PROFILE:?}" --region "$AWS_REGION" "$@"; }
principal=$(cloud sts get-caller-identity --query Arn --output text)
[[ $principal == "arn:aws:sts::$SANDBOX_ACCOUNT:assumed-role/FogBridge-Dev-$role/"* ]]
object=(--bucket "$ARTIFACT_BUCKET" --key "$key" --expected-bucket-owner "$SANDBOX_ACCOUNT")
case "$stage" in
  publish)
    checksum=$(printf '%s' "$SITE_SHA256" | python3 -IBS -c 'import sys,base64; sys.stdout.write(base64.b64encode(bytes.fromhex(sys.stdin.read())).decode())')
    cloud s3api put-object "${object[@]}" --body "$SITE_ZIP" --if-none-match '*' \
      --checksum-sha256 "$checksum" --server-side-encryption AES256 ;;
  verify)
    dir=$(mktemp -d)
    enc=$(cloud s3api get-object "${object[@]}" --query ServerSideEncryption --output text "$dir/site.zip")
    [[ $enc == AES256 && $(sha256sum "$dir/site.zip" | cut -d' ' -f1) == "$SITE_SHA256" ]]
    cmp "$SITE_ZIP" "$dir/site.zip" ;;
  prepare|activate)
    domain=""
    kind=CREATE
    rollback=(--on-stack-failure ROLLBACK)
    if [[ $stage == activate ]]; then
      kind=UPDATE
      rollback=()
      domain=$(cloud cloudformation describe-stacks --stack-name "$stack" --output text \
        --query "Stacks[0].Outputs[?OutputKey=='SiteDomain'].OutputValue | [0]")
      [[ $domain == "${APPROVED_SITE_DOMAIN:?}" && $domain =~ ^d[a-z0-9]+\.cloudfront\.net$ ]]
    fi
    cloud cloudformation create-change-set --stack-name "$stack" --change-set-type "$kind" \
      --change-set-name "$stack-$stage-$SITE_SHA256" --template-body "file://$template" \
      --role-arn "arn:aws:iam::$SANDBOX_ACCOUNT:role/FogBridge-Dev-HostCloudFormationExecution" \
      --no-disable-validation "${rollback[@]}" --parameters \
      "ParameterKey=SiteDomain,ParameterValue=$domain" "ParameterKey=BackendApiId,ParameterValue=$HTTP_API_ID" \
      "ParameterKey=SiteSha256,ParameterValue=$SITE_SHA256" "ParameterKey=ArtifactBucket,ParameterValue=$ARTIFACT_BUCKET" \
      "ParameterKey=DomainPrefix,ParameterValue=$DOMAIN_PREFIX" ;;
  inspect|execute)
    arn="arn:aws:cloudformation:$AWS_REGION:$SANDBOX_ACCOUNT"
    uuid='[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}'
    [[ ${HOST_STACK_ID:?} =~ ^$arn:stack/$stack/$uuid$ ]]
    [[ ${HOST_CHANGE_ID:?} =~ ^$arn:changeSet/$stack-(prepare|activate)-$SITE_SHA256/$uuid$ ]]
    pair=(--stack-name "$HOST_STACK_ID" --change-set-name "$HOST_CHANGE_ID")
    if [[ $stage == inspect ]]; then
      cloud cloudformation describe-change-set "${pair[@]}"
      cloud cloudformation describe-events --change-set-name "$HOST_CHANGE_ID"
      cloud cloudformation get-template "${pair[@]}" --template-stage Processed
    else
      [[ ${APPROVED_HOST_STACK_ID:?} == "$HOST_STACK_ID" && ${APPROVED_HOST_CHANGE_ID:?} == "$HOST_CHANGE_ID" ]]
      cloud cloudformation execute-change-set "${pair[@]}"
    fi ;;
esac
