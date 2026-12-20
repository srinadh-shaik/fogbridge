"""Single-user, read-only historical explorer. Run from the repository root."""

import json
import os
import re
import socket
from datetime import date
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from conditional_predictor import predict_delay
from config import TRAINING_CUTOFF
from connection_discovery import discover_connections
from station_pairs import con, get_station_pairs
from train_discovery import discover_trains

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
            names.update(
                con.execute(
                    f"SELECT station_code, max(station_name) FROM {table}"
                    + where
                    + "GROUP BY station_code",
                    cutoff,
                ).fetchall()
            )

    import config

    file = Path(getattr(config, "CLEAN_FILE", "missing.parquet"))

    if file.is_file() and not names:
        try:
            records = con.read_parquet(file.as_posix())

            if {"station_name", "station_code"} <= set(records.columns):
                names.update(
                    records.aggregate(
                        "station_code, max(station_name)",
                        "station_code",
                    ).fetchall()
                )

        except Exception as exc:
            print("Optional station directory unavailable", exc)

    return {
        "names": names,
        "trains": sorted(trains.items()),
    }


def query(params):
    if "connection_evidence" in params:
        from connection_evidence import connection_evidence

        return connection_evidence(con, TRAINING_CUTOFF, params)

    if "weather" in params:
        from station_weather import station_weather

        return station_weather(params)

    # Automatic historical connection discovery
    if "auto_connections" in params:
        from auto_connections import automatic_connections

        return automatic_connections(con, TRAINING_CUTOFF, params)

    if "connections" in params:
        options = discover_connections(
            params["source"][0],
            params["transfer"][0],
            params["target"][0],
            date.fromisoformat(params["date"][0]),
            int(params.get("transfer_minutes", ["15"])[0]),
        )

        return {
            "mode": "historical",
            "count": len(options),
            "options": options[:20],
            "training_cutoff": TRAINING_CUTOFF.isoformat(),
        }

    # Historical train discovery
    if "discover" in params:
        source = params["source"][0]
        target = params["target"][0]
        boarding_date = date.fromisoformat(params["date"][0])

        options = discover_trains(
            source,
            target,
            boarding_date,
        )

        return {
            "mode": "historical",
            "count": len(options),
            "options": options,
            "training_cutoff": TRAINING_CUTOFF.isoformat(),
        }

    # Train and station directory
    if "directory" in params:
        return directory()

    # Train number validation
    train = params["train"][0].strip()

    if not re.fullmatch(r"[0-9]{5}", train):
        raise ValueError

    # Station discovery for a selected train
    if "source" not in params:
        stops = {}

        for table in ("departures", "arrivals"):
            rows = con.execute(
                f"SELECT station_code FROM {table} "
                "WHERE train_number=? "
                "AND observed_at < ? "
                "AND scheduled_at < ? "
                "GROUP BY station_code "
                "ORDER BY min(seq), station_code",
                [
                    train,
                    TRAINING_CUTOFF,
                    TRAINING_CUTOFF,
                ],
            ).fetchall()

            stops[table] = [r[0] for r in rows]

        return stops

    # Historical delay prediction
    source = params["source"][0].upper()
    target = params["target"][0].upper()

    if any(not re.fullmatch(r"[A-Z0-9]{1,10}", code) for code in (source, target)):
        raise ValueError

    delay = int(params["delay"][0])

    if not -1440 <= delay <= 2880 or source == target:
        raise ValueError

    rows = get_station_pairs(
        train,
        source,
        target,
    )

    if "before" in params or "origin" in params:
        from research_window import prior_rows

        before = params["before"][0]
        rows, cutoff = prior_rows(rows, before, params["origin"][0], TRAINING_CUTOFF)
        prediction = predict_delay(train, source, target, delay, historical_rows=rows)
        prediction["training_cutoff"] = cutoff.isoformat()
        return {
            "before": before,
            "prediction": prediction,
            "records": [[r[1].isoformat(), r[8], r[9]] for r in rows],
            "quality": assess_data_quality(prediction),
        }

    prediction = predict_delay(
        train,
        source,
        target,
        delay,
        historical_rows=rows,
    )

    records = [[r[1].isoformat(), r[8], r[9]] for r in rows]

    # Optional local shadow verification
    if os.getenv("FOGBRIDGE_LOCAL_SHADOW") == "1":
        try:
            from history_shadow import compare_local_artifact

            status = compare_local_artifact(
                train,
                source,
                target,
                delay,
                records,
                prediction,
            )

            print(
                f"Local artifact shadow: {status}",
                flush=True,
            )

        except Exception:
            print(
                "Local artifact shadow: UNAVAILABLE",
                flush=True,
            )

    return {
        "prediction": prediction,
        "records": records,
        "quality": assess_data_quality(prediction),
    }


class ExclusiveHTTPServer(HTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_EXCLUSIVEADDRUSE,
                1,
            )

        super().server_bind()


class History(BaseHTTPRequestHandler):
    def do_GET(self):
        origin = self.headers.get("Origin")

        allowed_origins = (
            None,
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        )

        if self.headers.get("Host") != "127.0.0.1:8765" or origin not in allowed_origins:
            self.send_error(403)
            return

        url = urlsplit(self.path)

        if url.path != "/history":
            self.send_error(404)
            return

        try:
            body = json.dumps(
                query(parse_qs(url.query)),
                allow_nan=False,
            ).encode()

            status = 200

        except (KeyError, ValueError):
            body = json.dumps({"error": "Invalid train, station, date or delay."}).encode()
            status = 400

        except Exception as exc:
            print(type(exc).__name__, exc)

            body = json.dumps({"error": "Unable to read history. Check Python terminal."}).encode()
            status = 500

        self.send_response(status)

        if origin:
            self.send_header(
                "Access-Control-Allow-Origin",
                origin,
            )

        self.send_header(
            "Content-Type",
            "application/json",
        )

        self.send_header(
            "Cache-Control",
            "no-store",
        )

        self.send_header(
            "Content-Length",
            str(len(body)),
        )

        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    try:
        with ExclusiveHTTPServer(
            ("127.0.0.1", 8765),
            History,
        ) as server:
            print("FogBridge History Server")
            print("Running at http://127.0.0.1:8765")
            print("Training cutoff:", TRAINING_CUTOFF)
            print("Press Ctrl+C to stop.")

            server.serve_forever()

    except OSError as exc:
        if exc.errno in (98, 10048, 10013):
            raise SystemExit(
                "Port 8765 is occupied or unavailable. Check whether FogBridge is already running."
            ) from None
        raise

    except KeyboardInterrupt:
        print("\nHistory server stopped.")
