import re
import runpy
import signal
import subprocess
import sys
from pathlib import Path
from threading import Thread
from time import time

ROOT = Path(__file__).resolve().parent
THERMOCOUPLE_ERROR = "Thermocouple read failed:"
TEMPERATURE_LINE = re.compile(r"^Temperature:\s+(-?\d+(?:\.\d+)?)\s+C\b")


def main():
    app = runpy.run_path(str(ROOT / "web-server" / "web-app.py"))["app"]
    processes = []

    def read_thermocouple_output(output):
        try:
            with output:
                for line in output:
                    print(line, end="", flush=True)
                    match = TEMPERATURE_LINE.match(line)
                    if match:
                        temperature_c = float(match.group(1))
                        app.config["CUPSTONE_SENSOR_SAMPLE"] = {
                            "timestamp_ms": round(time() * 1000),
                            "temperature_c": temperature_c,
                            "temperature_f": temperature_c * 9 / 5 + 32,
                        }
                    elif line.startswith(THERMOCOUPLE_ERROR):
                        app.config["CUPSTONE_SENSOR_SAMPLE"] = {
                            "timestamp_ms": round(time() * 1000),
                            "error": line.removeprefix(THERMOCOUPLE_ERROR).strip(),
                        }
        finally:
            app.config["CUPSTONE_SENSOR_SAMPLE"] = {
                "timestamp_ms": round(time() * 1000), "error": "Thermocouple output stopped",
            }

    try:
        thermocouple = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "test-scripts" / "thermocouple_test.py")],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        processes.append(thermocouple)
        Thread(
            target=read_thermocouple_output,
            args=(thermocouple.stdout,),
            daemon=True,
        ).start()

        processes.append(subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "test-scripts" / "pwm_test.py")],
            cwd=ROOT,
            start_new_session=True,
        ))

        app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False)

    finally:
        app.extensions["csv_recorder"].stop()
        for process in processes:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)

        for process in processes:
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    main()
