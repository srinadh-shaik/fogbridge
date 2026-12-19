import pytest

from backend.domain.artifact_predictor import predict_from_artifact


@pytest.fixture
def artifact() -> dict:
    """Synthetic historical observations for unit testing."""
    return {
        "schema_version": 1,
        "model_version": "conditional-median-v1",
        "deployment_mode": "shadow_only",
        "sample_count": 3,
        "model_parameters": {
            "minimum_samples": 2,
            "delay_tolerances_min": [5, 10, 20, 30],
        },
        "observations": [
            ["2026-11-01", 15, 5],
            ["2026-11-02", 25, 29],
            ["2026-11-03", 30, 30],
        ],
    }


def test_conditional_prediction(artifact: dict) -> None:
    result = predict_from_artifact(artifact, 20)

    assert result["predicted_delay_min"] == 17
    assert result["median_delay_change_min"] == -3
    assert result["sample_size"] == 2
    assert result["fallback_used"] is False
    assert result["prediction_method"] == "conditional_historical"


def test_uncertainty_interval(artifact: dict) -> None:
    result = predict_from_artifact(artifact, 20)

    assert result["p10_delay_min"] == 11.4
    assert result["p90_delay_min"] == 22.6

    assert result["p10_delay_min"] <= result["predicted_delay_min"] <= result["p90_delay_min"]


def test_recovery_percentage(artifact: dict) -> None:
    result = predict_from_artifact(artifact, 20)

    assert result["recovery_percentage"] == 50
    assert result["increase_percentage"] == 50


def test_adaptive_tolerance(artifact: dict) -> None:
    result = predict_from_artifact(artifact, 35)

    assert result["matching_tolerance_min"] == 10
    assert result["sample_size"] == 2
    assert result["predicted_delay_min"] == 37


def test_persistence_fallback(artifact: dict) -> None:
    result = predict_from_artifact(artifact, 60)

    assert result["fallback_used"] is True
    assert result["prediction_method"] == "persistence_baseline"
    assert result["predicted_delay_min"] == 60
    assert result["sample_size"] == 1
    assert result["p10_delay_min"] is None
    assert result["p90_delay_min"] is None


def test_empty_observations(artifact: dict) -> None:
    artifact["observations"] = []
    artifact["sample_count"] = 0

    result = predict_from_artifact(artifact, 25)

    assert result["fallback_used"] is True
    assert result["sample_size"] == 0
    assert result["predicted_delay_min"] == 25


def test_negative_delay(artifact: dict) -> None:
    result = predict_from_artifact(artifact, -30)

    assert result["fallback_used"] is True
    assert result["predicted_delay_min"] == -30


def test_zero_delay(artifact: dict) -> None:
    result = predict_from_artifact(artifact, 0)

    assert result["fallback_used"] is False
    assert result["predicted_delay_min"] == 0


def test_invalid_schema(artifact: dict) -> None:
    artifact["schema_version"] = 999

    with pytest.raises(ValueError, match="Unsupported schema"):
        predict_from_artifact(artifact, 20)


def test_invalid_model_version(artifact: dict) -> None:
    artifact["model_version"] = "unknown-model"

    with pytest.raises(ValueError, match="Unsupported model"):
        predict_from_artifact(artifact, 20)


def test_reject_live_deployment(artifact: dict) -> None:
    artifact["deployment_mode"] = "live"

    with pytest.raises(ValueError, match="Only shadow"):
        predict_from_artifact(artifact, 20)


def test_sample_count_mismatch(artifact: dict) -> None:
    artifact["sample_count"] = 100

    with pytest.raises(ValueError, match="Sample count mismatch"):
        predict_from_artifact(artifact, 20)


@pytest.mark.parametrize("minimum", [0, 1, -1, True, 2.5])
def test_invalid_minimum_samples(
    artifact: dict,
    minimum: object,
) -> None:
    artifact["model_parameters"]["minimum_samples"] = minimum

    with pytest.raises(ValueError, match="Invalid minimum"):
        predict_from_artifact(artifact, 20)


@pytest.mark.parametrize(
    "tolerances",
    [
        [],
        [-5, 10],
        [10, 5],
        [5, 5, 10],
        [5, True],
    ],
)
def test_invalid_tolerances(
    artifact: dict,
    tolerances: list,
) -> None:
    artifact["model_parameters"]["delay_tolerances_min"] = tolerances

    with pytest.raises(ValueError):
        predict_from_artifact(artifact, 20)


@pytest.mark.parametrize(
    "delay",
    [None, "20", 20.5, True, False],
)
def test_invalid_current_delay(
    artifact: dict,
    delay: object,
) -> None:
    with pytest.raises(ValueError, match="Current delay"):
        predict_from_artifact(artifact, delay)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "observation",
    [
        ["2026-11-01", 10],
        ["2026-11-01", "10", 20],
        ["2026-11-01", 10, None],
        ["2026-11-01", True, 20],
    ],
)
def test_invalid_observation(
    artifact: dict,
    observation: list,
) -> None:
    artifact["observations"][0] = observation

    with pytest.raises(ValueError, match="Invalid historical"):
        predict_from_artifact(artifact, 20)


def test_deterministic_prediction(artifact: dict) -> None:
    first = predict_from_artifact(artifact, 20)
    second = predict_from_artifact(artifact, 20)

    assert first == second
