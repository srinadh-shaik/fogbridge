"""Build the local FogBridge station index from existing historical codes."""

import json
import re
from pathlib import Path

ATTRIBUTION = {
    "source": "bharatlas (CRIS, PM GatiShakti, Wikidata)",
    "url": "https://bharatlas.com/view/ir_stations",
    "license": "https://creativecommons.org/licenses/by/4.0/",
    "changes": "Filtered to historical codes, cleaned names and selected fields.",
}


def clean(value):
    text = " ".join(str(value or "").split())
    if text.lower() in {"none", "null", "na", "n/a", "-", "unknown"} or "<" in text or ">" in text:
        return ""
    return text.title() if text.isupper() else text


def build(con, path):
    rows = con.execute("""
        WITH codes AS (
            SELECT station_code FROM arrivals
            UNION SELECT station_code FROM departures
        )
        SELECT c.station_code, s.sttnname, s.label, s.district, s.state,
               s.city, s.match_confidence, s.code
        FROM codes c LEFT JOIN read_parquet(?) s
          ON c.station_code = upper(trim(s.stn_code))
        WHERE c.station_code IS NOT NULL
        ORDER BY c.station_code
    """, [str(path)]).fetchall()
    stations = {}
    for code, primary, label, district, state, city, confidence, secondary in rows:
        if code in stations:
            raise ValueError(f"Duplicate station code {code}")
        name = clean(primary)
        alias = clean(label)
        method = "primary" if name else "code"
        if not name and str(confidence).lower() in {"medium", "high"}:
            if str(secondary or "").strip().upper() == code and re.search(
                r"\s+railway station$", alias, re.I
            ):
                name = re.sub(r"\s+railway station$", "", alias, flags=re.I).strip()
                method = "label" if name else "code"
        stations[code] = {
            "name": name, "district": clean(district), "state": clean(state),
            "city": clean(city), "method": method,
        }
    if not stations:
        raise ValueError("No historical codes found")
    return {"attribution": ATTRIBUTION, "stations": stations}


def main():
    import config
    from station_pairs import con

    folder = Path(config.CLEAN_FILE).resolve().parent.parent
    data = build(con, folder / "raw" / "station_directory.parquet")
    stations = data["stations"]
    out = Path(__file__).resolve().parents[1] / "web/public/fog-stations.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
    print("Total historical codes", len(stations))
    for method in ("primary", "label", "code"):
        print(method, sum(s["method"] == method for s in stations.values()))
    for code in ("BZA", "OGL", "MAS", "AWY", "ERS"):
        print(code, stations.get(code))
    print("Saved", out)


if __name__ == "__main__":
    main()
