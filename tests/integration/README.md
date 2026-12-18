# Integration tests

Integration tests run against a LocalStack instance or an AWS sandbox account.

## Prerequisites

- Docker (for LocalStack) or valid AWS credentials in the sandbox account
- Environment variable `FOGBRIDGE_ENV=integration`
- `AWS_ENDPOINT_URL` set to `http://localhost:4566` for LocalStack

## Running

```bash
pytest tests/integration/ -v
```

No integration tests exist yet. This directory is a placeholder for the
infrastructure team to add stack-level tests once the CDK constructs are ready.
