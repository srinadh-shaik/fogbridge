"""Single-user, read-only historical explorer. Run from the repository root."""
import json
import os
import re
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from conditional_predictor import predict_delay
from config import TRAINING_CUTOFF
from station_pairs import con, get_station_pairs

from backend.domain.data_quality import assess_data_quality


@lru_cache(maxsize=1)
def directory():
    names = {}
    trains = {}
    for table in ("departures", "arrivals"):
        columns = {r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()}
        name = "max(train_name)" if "train_name" in columns else "NULL"
        where = " WHERE scheduled_at < ? AND observed_at < ? "
        cutoff = [TRAINING_CUTOFF] * 2
        for number, title in con.execute(
            f"SELECT train_number, {name} FROM {table}" + where + "GROUP BY train_number",
            cutoff,
        ).fetchall():
            trains[str(number)] = title or trains.get(str(number), "")
        if "station_name" in columns:
            names.update(con.execute(
                f"SELECT station_code, max(station_name) FROM {table}" + where
                + "GROUP BY station_code", cutoff,
            ).fetchall())
    import config
    # Some preprocessing versions keep names only in clean_arrivals.
    file = Path(getattr(config, "CLEAN_FILE", "missing.parquet"))
    if file.is_file() and not names:
        try:
            records = con.read_parquet(file.as_posix())
            if {"station_name", "station_code"} <= set(records.columns):
                names.update(records.aggregate(
                    "station_code, max(station_name)", "station_code"
                ).fetchall())
        except Exception as exc:
            print("Optional station directory unavailable", exc)
    return {"names": names, "trains": sorted(trains.items())}


def query(params):
    if "directory" in params:
        return directory()
    train = params["train"][0].strip()
    if not re.fullmatch(r"[0-9]{5}", train):
        raise ValueError
    if "source" not in params:
        stops = {}
        for table in ("departures", "arrivals"):
            rows = con.execute(
                f"SELECT station_code FROM {table} WHERE train_number=? "
                "AND observed_at < ? AND scheduled_at < ? "
                "GROUP BY station_code ORDER BY min(seq), station_code",
                [train, TRAINING_CUTOFF, TRAINING_CUTOFF],
            ).fetchall()
            stops[table] = [r[0] for r in rows]
        return stops
    source, target = params["source"][0].upper(), params["target"][0].upper()
    if any(not re.fullmatch(r"[A-Z0-9]{1,10}", code) for code in (source, target)):
        raise ValueError
    delay = int(params["delay"][0])
    if not -1440 <= delay <= 2880 or source == target:
        raise ValueError
    rows = get_station_pairs(train, source, target)
    prediction = predict_delay(train, source, target, delay, historical_rows=rows)
    records = [[r[1].isoformat(), r[8], r[9]] for r in rows]
    if os.getenv("FOGBRIDGE_LOCAL_SHADOW") == "1":
        try:
            from history_shadow import compare_local_artifact

            status = compare_local_artifact(train, source, target, delay, records, prediction)
            print(f"Local artifact shadow: {status}", flush=True)
        except Exception:
            # Optional diagnostics cannot change the result of the historical explorer.
            print("Local artifact shadow: UNAVAILABLE", flush=True)
    return {
        "prediction": prediction,
        "records": records,
        "quality": assess_data_quality(prediction),
    }


class History(BaseHTTPRequestHandler):
    def do_GET(self):
        origin = self.headers.get("Origin")
        if self.headers.get("Host") != "127.0.0.1:8765" or origin not in (
            None, "http://localhost:5173", "http://127.0.0.1:5173"
        ):
            self.send_error(403)
            return
        url = urlsplit(self.path)
        if url.path != "/history":
            self.send_error(404)
            return
        try:
            body = json.dumps(query(parse_qs(url.query)), allow_nan=False).encode()
            status = 200
        except (KeyError, ValueError):
            body, status = b'{"error":"Check the train, stations and delay."}', 400
        except Exception as exc:
            print(type(exc).__name__, exc)
            body, status = b'{"error":"Unable to read history. Check Python terminal."}', 500
        self.send_response(status)
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    with HTTPServer(("127.0.0.1", 8765), History) as server:
        print("History ready on 127.0.0.1:8765. Training cutoff", TRAINING_CUTOFF)
        server.serve_forever()
