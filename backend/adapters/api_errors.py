"""Passenger-safe assessment errors, independent of the HTTP transport."""

_MESSAGES = {
    "INVALID_JSON": "Send one valid UTF-8 JSON object with unique fields and finite numbers.",
    "INVALID_REQUEST": "Check the request body and remove any query parameters.",
    "ROUTE_NOT_FOUND": "The requested route was not found.",
    "METHOD_NOT_ALLOWED": "This method is unavailable for the requested route.",
    "REQUEST_TOO_LARGE": "Keep the request within 8 KiB.",
    "UNSUPPORTED_MEDIA_TYPE": "Send uncompressed UTF-8 JSON with Content-Type application/json.",
    "UNKNOWN_FIELD": "Only include fields supported by the selected mode.",
    "VALIDATION_ERROR": "Check the highlighted journey details.",
    "UNSUPPORTED_MODE": "Select live or simulation mode.",
    "UNKNOWN_SCENARIO": "Select a supported simulation scenario.",
    "INVALID_JOURNEY_DATES": "Check the boarding and train origin dates.",
    "INVALID_STATION_COMBINATION": "Choose three different stations.",
    "INVALID_CONNECTION_CHRONOLOGY": "Choose an onward departure after the scheduled arrival.",
    "RATE_LIMITED": "Too many requests. Please try again later.",
    "LIVE_DISABLED": "Live assessments are currently disabled.",
    "RAILWAY_UNAVAILABLE": "We could not retrieve the timetable. Please try again later.",
    "PROVIDER_QUOTA_EXHAUSTED": "The railway data service has reached its monthly limit.",
    "ASSESSMENT_DEADLINE_EXCEEDED": "The assessment took too long. Please try again later.",
    "INTERNAL_ERROR": "We could not complete this assessment. Please try again later.",
}

_FIELD_MESSAGES = {
    "REQUIRED": "Provide this field.",
    "NULL_NOT_ALLOWED": "This field cannot be null.",
    "INVALID_TYPE": "Enter this value as text.",
    "INVALID_TRAIN_NUMBER": "Enter one to six digits as text, keeping any leading zeroes.",
    "SAME_TRAIN": "Choose a different onward train.",
    "INVALID_STATION_CODE": "Enter one to ten letters A–Z or digits without spaces.",
    "INVALID_TRANSFER_MINUTES": "Enter a whole number of minutes from 0 through 1440.",
    "INVALID_DATE": "Enter a valid calendar date in YYYY-MM-DD format.",
    "BOARDING_ORDER": "Board the onward train on or after the first boarding date.",
    "ORIGIN_OFFSET": "Use the boarding date or a date up to 30 days earlier.",
    "OUTSIDE_BOARDING_WINDOW": "Choose a date within the supported boarding period.",
}


class ApiError(Exception):
    """A public error code with an optional validation detail for a known field."""

    def __init__(self, code: str, *, field: str | None = None, reason: str | None = None) -> None:
        super().__init__(_MESSAGES[code])
        self.code = code
        self.fields = []
        if field is not None and reason is not None:
            self.fields.append({"field": field, "code": reason, "message": _FIELD_MESSAGES[reason]})

    def to_dict(self, request_id: str) -> dict:
        """Attach the server's correlation ID without exposing exception context."""
        error: dict = {"code": self.code, "message": _MESSAGES[self.code], "request_id": request_id}
        if self.fields:
            error["fields"] = self.fields
        return {"error": error}
