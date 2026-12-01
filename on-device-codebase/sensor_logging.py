# Record sensor snapshots only while a user has started a manual log.

import csv
from datetime import datetime, timezone
import logging
from math import isfinite
from threading import Event, Lock, Thread
from time import monotonic, time
from uuid import uuid4


COLUMNS = (
    "timestamp_utc", "elapsed_s", "sensors_enabled", "probe",
    "temperature_c", "temperature_f", "error", "fan_percent", "heater_on",
    "roast_state", "profile_id", "roast_elapsed_s", "stage", "target_inlet_c",
    "heater_duty_percent", "estimated_bean_c", "time_offset_s", "first_crack_s",
    "raw_temperature_c", "raw_temperature_f",
)


class CsvRecorder:
    def __init__(self, sample_source, data_directory):
        self.sample_source = sample_source
        self.data_directory = data_directory
        self.lock = Lock()
        self.session = None

    def _status(self):
        session = self.session
        if session is None:
            return {"active": False, "filename": None, "rows": 0, "elapsed_s": 0, "error": None}
        elapsed = session["elapsed_s"]
        if session["active"]:
            elapsed = monotonic() - session["started_monotonic"]
        return {
            "active": session["active"], "filename": session["filename"],
            "rows": session["rows"], "elapsed_s": round(elapsed, 1),
            "error": session["error"],
        }

    def status(self):
        with self.lock:
            return self._status()

    def start(self):
        with self.lock:
            if self.session and self.session["active"]:
                return self._status()
            directory = self.data_directory()
            directory.mkdir(parents=True, exist_ok=True)
            now = datetime.now(timezone.utc)
            filename = f"manual-{now:%Y%m%dT%H%M%S.%fZ}-{uuid4().hex[:8]}.csv"
            output = (directory / filename).open("x", newline="", encoding="utf-8")
            try:
                writer = csv.writer(output)
                writer.writerow(COLUMNS)
                output.flush()
            except OSError:
                output.close()
                (directory / filename).unlink(missing_ok=True)
                raise
            session = {
                "active": True, "filename": filename, "file": output, "writer": writer,
                "rows": 0, "elapsed_s": 0, "error": None, "stop": Event(),
                "started_ms": now.timestamp() * 1000, "started_monotonic": monotonic(),
                "last_timestamp": None,
            }
            thread = Thread(target=self._record, args=(session,), name="Cupstone CSV recorder", daemon=True)
            session["thread"] = thread
            self.session = session
            try:
                thread.start()
            except RuntimeError:
                session["error"] = "Could not start the recording worker."
                self._close(session)
                raise
            return self._status()

    def _close(self, session):
        session["active"] = False
        session["stop"].set()
        session["elapsed_s"] = monotonic() - session["started_monotonic"]
        try:
            session["file"].close()
        except OSError:
            session["error"] = "Could not finish writing the CSV file."

    def stop(self):
        with self.lock:
            session = self.session
            if session and session["active"]:
                self._close(session)
            status = self._status()
        if session and session["thread"].ident is not None:
            session["thread"].join(timeout=3)
        return status

    def _record(self, session):
        while not session["stop"].is_set():
            try:
                sample = self.sample_source()
                timestamp = sample.get("timestamp_ms", int(time()) * 1000)
                if not isinstance(timestamp, (int, float)) or not isfinite(timestamp):
                    raise ValueError("Invalid sample timestamp")
                with self.lock:
                    if self.session is not session or not session["active"]:
                        return
                    # Start with new samples and skip repeated dashboard snapshots.
                    if timestamp >= session["started_ms"] and timestamp != session["last_timestamp"]:
                        self._write_sample(session, sample, timestamp)
                        session["last_timestamp"] = timestamp
            except Exception:
                logging.exception("Manual CSV recording failed")
                with self.lock:
                    if self.session is session and session["active"]:
                        session["error"] = "Recording stopped because sensor data could not be written."
                        self._close(session)
                return
            session["stop"].wait(0.1)

    def _write_sample(self, session, sample, timestamp):
        enabled = sample.get("enabled", True)
        probes = sample.get("thermocouples")
        if probes is None:
            probes = [dict(sample, name=sample.get("name", "Thermocouple"))]
        if not probes:
            probes = [{"name": ""}]
        captured = datetime.fromtimestamp(timestamp / 1000, timezone.utc).isoformat(timespec="milliseconds")
        for probe in probes:
            temperature = probe.get("temperature_c")
            valid = enabled and not probe.get("error") and isinstance(temperature, (int, float)) and isfinite(temperature)
            error = probe.get("error", "") if enabled else "Sensors off"
            fan = sample.get("fan_percent")
            fan_valid = isinstance(fan, (int, float)) and isfinite(fan) and 0 <= fan <= 100
            heater = sample.get("heater_on")
            roast = sample.get("roast", {})
            session["writer"].writerow((
                captured, round((timestamp - session["started_ms"]) / 1000, 3),
                int(bool(enabled)), probe.get("name", ""),
                temperature if valid else "", round(temperature * 9 / 5 + 32, 3) if valid else "",
                error, fan if fan_valid else "", int(heater) if isinstance(heater, bool) else "",
                *[roast.get(key, "") for key in ("state", "profile_id", "elapsed_s", "stage", "target_inlet_c",
                    "heater_duty_percent", "estimated_bean_c", "time_offset_s")],
                ";".join(str(value) for value in roast.get("first_crack_s", [])),
                probe.get("raw_temperature_c", "") if valid else "",
                round(probe["raw_temperature_c"] * 9 / 5 + 32, 3) if valid and "raw_temperature_c" in probe else "",
            ))
            session["rows"] += 1
        # Each published snapshot is available for download immediately.
        session["file"].flush()
