# Domain layer

Pure business logic. No AWS SDK imports are allowed in this package.

## Modules

| Module | Status | Responsibility |
|--------|--------|----------------|
| `models.py` | foundation | Pydantic-ready dataclasses; enforces timezone-aware datetimes |
| `risk.py` | placeholder | Connection risk scoring with uncertainty |
| `timetable.py` | placeholder | Synthetic timetable queries |
| `alternatives.py` | placeholder | Alternative routing engine |

## Rules

1. Every `datetime` field must be timezone-aware. `_assert_aware` will raise `ValueError` on naive datetimes.
2. No `boto3`, `aws_lambda_powertools`, or any AWS package may be imported here.
3. All public functions must have type annotations.
4. Place tests for this layer in `tests/unit/`.
