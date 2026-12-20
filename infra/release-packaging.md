# FogBridge dev release packaging

**Local only. A passing verification authorizes no AWS operation.** This implements
the local part of [option C](developer-deployment-policy.md#decision-and-alternatives).
An independent publisher controls release bytes. The developer preparation
proposal covers two object reads and named change-set preparation and inspection.
An independently authorized operator controls execution and recovery.

## Offline rehearsal

Use Bash, Git with all objects present, the project's Python 3.12 environment
and a trusted, stationary Linux checkout. The tools use only local Git, the
Python standard library and repository modules. No profiles, SAM CLI, Docker,
SDK, network, frontend, historical data or prior build are needed. Run the
following from the repository root. Keep the output parent private and outside
Git checkouts. Use a new absolute directory name for each build.

```bash
source .venv/bin/activate
set -eu
work=$(mktemp -d /tmp/fogbridge-release.XXXXXXXX)
dev=(--development --commit "$(git rev-parse HEAD)" --bucket example-dev-artifacts
     --region ap-south-1 --stack fogbridge-dev --prefix fogbridge/dev/)
for run in a b; do
  python -IBS infra/package_release.py "${dev[@]}" --output "$work/$run"
  python -IBS infra/verify_release.py "${dev[@]}" --release "$work/$run"
done
for file in lambda.zip template.json manifest.json SHA256SUMS; do
  cmp "$work/a/$file" "$work/b/$file"
done
(cd "$work/a" && sha256sum -c SHA256SUMS)
python -IBS infra/verify_release.py "${dev[@]}" --release "$work/a" \
  --render-policy-for 000000000000
python -m pytest tests/integration/test_sam_release*.py tests/integration/test_sam_deployment_policy.py -q
```

`--development` records the actual Git status, base HEAD, tooling hashes and
a null reviewed commit. It allows uncommitted release tooling. The runtime,
allowlist and source template must still match the selected Git blobs and the
reviewed simulation baseline. Even a clean development build is ineligible for
publication. Verification requires matching source mode, tools and dirty flag.
Keep unrelated local changes out of final builds.

## Final local procedure after commit and review

1. Select the full approved 40-character Git commit from an independent review
   record. Review the tooling, policy renderer, allowlist, sources, IAM routes,
   both role names and dev parameters. Confirm the approved dot-free bucket
   separately. Use a clean checkout of that revision. Supply `APPROVED_COMMIT`
   and `ARTIFACT_BUCKET` privately in the shell. Avoid shell tracing.
2. Build twice. The tools reject a different HEAD, staged or unstaged changes
   and non-ignored untracked files in final mode. They also compare raw Git
   blobs for all release inputs, including the tooling. Git status excludes
   ignored build output. Keep the checkout and parent directories under
   exclusive control throughout the run.

```bash
source .venv/bin/activate
set -eu
umask 077
scope=(--commit "${APPROVED_COMMIT:?}" --bucket "${ARTIFACT_BUCKET:?}"
       --region ap-south-1 --stack fogbridge-dev --prefix fogbridge/dev/)
mkdir -p "$HOME/fogbridge-releases"
work=$(mktemp -d "$HOME/fogbridge-releases/dev.XXXXXXXX")
for run in a b; do
  python -IBS infra/package_release.py "${scope[@]}" --output "$work/$run"
  python -IBS infra/verify_release.py "${scope[@]}" --release "$work/$run"
done
for file in lambda.zip template.json manifest.json SHA256SUMS; do
  cmp "$work/a/$file" "$work/b/$file"
done
(cd "$work/a" && sha256sum lambda.zip template.json manifest.json)
```

3. The independent reviewer repeats the build from their own trusted clean
   checkout with the approved inputs. Verify the candidate directory against
   that checkout, compare all bytes to the independent build and inspect the
   manifest, template and test evidence. Use the absolute candidate path as
   `RELEASE_DIR`. A local match establishes consistency with the selected
   sources. Hashes alone cannot authenticate a publisher or prove approval.
4. Record the commit, exact scope, parameters, ZIP, template and manifest
   digests and sign-off in a protected record outside developer control. Keep
   timestamps, reviewer identity and other variable approval data there.
   Obtain `TRUSTED_MANIFEST_SHA256` from that independent record. An adjacent
   checksum file is replaceable along with the release.
5. Recheck the frozen candidate. To render the preparation proposal, supply
   the independently confirmed account number as `SANDBOX_ACCOUNT`. Keep
   the resulting private document outside the checkout and release directory.

```bash
check=("${scope[@]}" --release "${RELEASE_DIR:?}" --manifest-sha256 "${TRUSTED_MANIFEST_SHA256:?}")
python -IBS infra/verify_release.py "${check[@]}"
review=$(mktemp -d "$HOME/fogbridge-releases/review.XXXXXXXX")
python -IBS infra/verify_release.py "${check[@]}" \
  --render-policy-for "${SANDBOX_ACCOUNT:?}" > "$review/preparation.json"
```

Use only successful output. The verifier calls the [existing renderer](../tests/integration/deployment_policy.py)
with recomputed digests and explicit scope. Ordinary checks use a zero-filled
synthetic account. Rendering emits only policy JSON on stdout after verification.
The manifest omits the account. The proposal pins the account-specific
`FogBridge-Dev-CloudFormationExecution` role. It grants no uploads, deletes,
execution, IAM edits, unrelated role passing, direct invocation, gateway
management or other stacks. Other grants and actual authorization remain
unverified. Follow the [gateway review](gateway-policy.md) separately for the
administrator's initial and exact-ID proposals. These tools create no bootstrap
window.

## Exact release format

The new directory is reserved with exclusive creation and mode 0700. No existing
file or directory is replaced. Paths with traversal or symlinks are refused.
A complete release has exactly four regular files. Never use an incomplete
directory or rely on the presence of a filename alone.

| File | Meaning |
| --- | --- |
| `lambda.zip` | The 31 allowlisted Python files at `backend/…`, including package initializers. No enclosing directory, directory entries, bytecode or dependencies. |
| `template.json` | A separate SAM input. Only `Resources.AssessmentFunction.Properties.CodeUri` changes from `build/runtime/` to the S3 URI below. |
| `manifest.json` | Deterministic schema version 1, including source evidence and the identities of both publishable objects. |
| `SHA256SUMS` | Written last. SHA-256 of each of the preceding three final files, two ASCII spaces, local filename and LF, in table order. |

The packager reads [runtime-files.txt](runtime-files.txt) through
[package_runtime.py](package_runtime.py)'s path and regular-file checks. It
ignores stale builds. ZIP members use sorted ASCII paths with forward slashes,
ZIP_STORED, Unix regular mode 0644, version 2.0, timestamp 2000-01-01 00:00:00
in ZIP calendar fields, no extra fields and no comments. Source mtimes, umask,
filesystem order, host name and local paths do not enter the bytes. Use the
same reviewed Python 3.12 toolchain. Recompare bytes after interpreter or
standard-library changes. No compression library version enters this format.

Both JSON files use UTF-8, sorted keys, two-space indentation, ASCII escapes,
LF and one final newline. Duplicate keys and non-finite numbers fail. The
verifier checks the explicit IAM and simulation restrictions and the digest of
the entire canonical template with local CodeUri restored. It also compares
that structure with the selected source, including parameters, CORS, tags,
outputs, concurrency, throttles and retention. Any baseline change needs a
fresh review of the pins in [release.py](release.py) and regression tests.

### Manifest schema version 1

| Fields | Interpretation |
| --- | --- |
| `schema_version`, `source` | Integer 1. Source contains `base_commit`, `reviewed_commit`, Boolean `dirty`, `mode` (development or reviewed) and `tooling_sha256` by repository path. Reviewed mode records the supplied commit as the operator's selection. |
| `environment`, `region`, `stack`, `bucket`, `prefix` | dev, ap-south-1, fogbridge-dev, approved bucket and fogbridge/dev/ respectively. |
| `runtime` | Raw `allowlist_sha256`, `file_count`, total `bytes`, `files` mapping each ZIP path to its SHA-256, and `aggregate_sha256` over sorted sha256sum lines with the `infra/build/runtime/` path prefix. |
| `zip`, `template` | Each contains `sha256`, `bytes`, `key` and S3 object `arn`. Template also contains `url`. |
| `change_set_name`, `lambda`, `simulation_only`, `authorization` | Derived name, function name/handler/runtime/architecture, Boolean true and AWS_IAM. The native handler is `backend.adapters.handlers.http_api.handler`. |

Let Z be SHA-256 of the final ZIP, T of the serialized packaged template and
M of the final manifest, all lowercase hex. The runtime aggregate covers a
different representation. M appears only in external checksums and reports.
For bucket B, substitute the complete digests in these bindings.

```text
CodeUri        s3://B/fogbridge/dev/code/Z.zip
ZIP ARN        arn:aws:s3:::B/fogbridge/dev/code/Z.zip
Template ARN   arn:aws:s3:::B/fogbridge/dev/templates/T.json
TemplateURL    https://B.s3.ap-south-1.amazonaws.com/fogbridge/dev/templates/T.json
ChangeSetName  fogbridge-dev-T
```

Verification never imports or extracts a supplied archive. It caps the ZIP
at 512 KiB, each JSON file at 64 KiB and checksums at 1 KiB. It requires
exact source names, lengths, total size and stored metadata before reading
members, checks CRC and content, then compares the complete archive against
canonical bytes. It rebuilds all manifest fields and checksums. The test suite
separately imports a fresh verified ZIP with sockets blocked, checking health,
all 16 scenarios and HTTP 503 `LIVE_DISABLED`.

## Future AWS gates, unexecuted

Every account operation needs separate authorization. Follow the full
[developer gates](developer-deployment-policy.md#future-aws-verification-and-gono-go-gates)
and [gateway gates](gateway-policy.md#authorization-gates-for-a-future-administrator).

6. Under separate validation authority, have the administrator validate the
   exact private documents through IAM Access Analyzer ValidatePolicy. Inspect
   every page, resolve findings and retain private evidence. Earlier reported
   zero findings for synthetic proposals establish only static validation.
7. Obtain administrative approval for each stage after verifying account,
   isolation, trust, effective permissions, bucket controls, positive and
   negative controls, costs, rollback and cleanup authority. Keep bootstrap
   access out of developer sessions. Stop if any prerequisite is unresolved.
8. The trusted publisher alone publishes Z then T at the exact approved keys
   over TLS using conditional single PUTs with `If-None-Match: *`. On conflict
   stop and verify existing bytes. Block unconditional writes, copies,
   replacement and deletion by any principal through review, execution and
   rollback. A content-addressed key cannot enforce this freeze.
9. Independently retrieve both full objects and hash their bytes against the
   protected record before preparation, at approval and immediately before
   execution. HEAD, ETags and filenames alone are insufficient.
10. After confirming stack absence, authorize only preparation of CREATE for
    the exact URL, name and CloudFormation role. Require validation enabled,
    rollback on failure, dev, empty DemoOrigin, reserved concurrency false and
    the approved account's root-path `FogBridge-Dev-LambdaExecution` ARN.
    Review the request, paginated results and full stack and change-set IDs.
    End preparation access.
11. The administrator retrieves Original and Processed by ID. Inspect every
    generated resource, integration, Lambda permission, role, parameter,
    replacement and deletion. Require only the intended IAM routes, default
    stage, throttles, log group and simulation Lambda. Reject unexpected
    capabilities, macros, imports, public paths or live controls.
12. Separately authorize execution by full ID after rechecking the freeze,
    hashes, validation and recovery coverage. Monitor stabilization or
    rollback. Verify signed and denied requests only under separate approval.
    Reconcile the physical API ID and retire temporary access per gateway gates.

## Failure and cleanup

Stop on any mismatch. Preserve suspect evidence privately, investigate the
source, configuration and tool versions, then rebuild in a fresh directory
and repeat approval. Never repair a release in place. The local owner removes
disposable builds after review. Keep approved evidence and rollback artifacts
for the agreed recovery period. The administrator owns failed or stale sets,
review stacks, bootstrap revocation, orphan checks, recovery and eventual
object cleanup after checking references. Never retry with expanded permissions
or delete logs or objects without explicit authorization.
