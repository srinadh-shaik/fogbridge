# Infrastructure (AWS CDK)

CDK TypeScript project — not yet initialised.

## Planned stacks

| Construct | Service |
|-----------|---------|
| `FogBridgeApiStack` | API Gateway HTTP API + Lambda integrations |
| `FogBridgeDataStack` | DynamoDB single-table |
| `FogBridgeEventsStack` | EventBridge custom bus + rules, SNS topic |

## Bootstrap

```bash
cd infra
npm install
npx cdk bootstrap
```

## Deploy

```bash
npx cdk deploy --all
```

No AWS resources are created until this stack is deployed. The CDK project
files will be added here — do not add any account IDs, region strings, or
credentials to this directory.
