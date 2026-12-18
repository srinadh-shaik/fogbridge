# Adapter layer

AWS boundary — translates between domain objects and AWS services.

## Planned modules

| Module | Responsibility |
|--------|----------------|
| `dynamodb.py` | DynamoDB repository: get/put/query Journeys, Legs, Observations, Alternatives |
| `eventbridge.py` | Publish `ObservationRecorded` and `ConnectionRiskElevated` events |
| `sns.py` | Publish passenger notifications via SNS |
| `handlers/journey.py` | Lambda handler: Create, Get, DelayPreview, Alternatives |
| `handlers/observation.py` | Lambda handler: SubmitObservation |
| `handlers/risk_calculator.py` | Lambda handler: recalculate risk on ObservationRecorded event |

## Rules

1. No business logic here — call domain functions and translate results.
2. All environment variables (table name, bus ARN, topic ARN) are read from `os.environ`; no hardcoded values.
3. Secrets are never logged or returned in responses.
