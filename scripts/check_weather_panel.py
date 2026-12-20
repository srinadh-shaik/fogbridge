"""Offline checks, using synthetic provider responses."""

from unittest.mock import patch

import station_weather as wx

params = {"weather": ["demo"], "station": ["OGL"], "at": ["2026-11-29T23:45:00+05:30"]}
demo = wx.station_weather(params)
assert demo["visibility"] == 150 and demo["fog"] == "FOG"
assert demo["time"].startswith("2026-11-30T00:00")
params["weather"] = ["archive"]
params["at"] = ["2020-11-29T23:45:00+05:30"]
sample = {
    "hourly_units": {
        "weather_code": "wmo code",
        "visibility": "m",
        "temperature_2m": "°C",
        "relative_humidity_2m": "%",
    },
    "hourly": {
        "time": ["2020-11-30T00:00"],
        "visibility": [0],
        "weather_code": [2],
        "temperature_2m": [21],
        "relative_humidity_2m": [88],
    },
}
site = {"OGL": {"weather_location": {"lat": 15.5, "lon": 80.0}}}
with patch.object(wx, "locations", return_value=site), patch.object(wx, "fetch") as fetch:
    fetch.return_value = sample, "2020-12-01T00:00:00+05:30"
    result = wx.station_weather(params)
    assert result["fog"] == "NOT_INDICATED" and result["visibility"] == 0
    assert result["humidity"] == 88 and result["temperature"] == 21
    assert fetch.call_args.args[3] == "2020-11-30"
    fetch.side_effect = TimeoutError
    params["weather"] = ["forecast"]
    assert not wx.station_weather(params)["available"]
    assert fetch.call_args.args[0] == "forecast"
    params["station"] = ["NONE"]
    assert not wx.station_weather(params)["available"]
    assert fetch.call_count == 2
print("Weather panel checks passed")

params.update(weather=["current"], station=["OGL"])
now = wx.datetime.now(wx.IST).replace(second=0, microsecond=0)
payload = {
    "current_units": sample["hourly_units"],
    "current": {
        "time": now.strftime("%Y-%m-%dT%H:%M"),
        "weather_code": 45,
        "visibility": 190,
        "temperature_2m": 24,
        "relative_humidity_2m": 93,
    },
}
with patch.object(wx, "locations", return_value=site), patch.object(wx, "fetch") as fetch:
    fetch.return_value = payload, now.isoformat()
    result = wx.station_weather(params)
    assert result["fog"] == "FOG" and result["visibility"] == 190
    assert fetch.call_args.args[0] == "current"
    assert result["time"] == now.isoformat()
    params["background"] = ["1"]
    result = wx.station_weather(params)
    for job in wx._jobs.values():
        job.result(timeout=2)
    assert wx.station_weather(params)["available"]
    del params["background"]
    payload["current"]["time"] = "2020-01-01T12:00"
    assert not wx.station_weather(params)["available"]
print("Current conditions, background lookup and stale data checks passed")
