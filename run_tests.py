import re
import runpy
import signal
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from threading import Thread

from flask import before_render_template

ROOT = Path(__file__).resolve().parent
TEMPERATURE_LINE = re.compile(r"^Temperature:\s+(-?\d+(?:\.\d+)?)\s+C\b")


def main():
    app = runpy.run_path(str(ROOT / "web-server" / "web-app.py"))["app"]
    latest_sample = {}
    processes = []

    def read_thermocouple_output(output):
        nonlocal latest_sample

        with output:
            for line in output:
                print(line, end="", flush=True)
                match = TEMPERATURE_LINE.match(line)
                if match:
                    temperature_c = float(match.group(1))
                    latest_sample = {
                        "temperature_c": temperature_c,
                        "temperature_f": temperature_c * 9 / 5 + 32,
                        "sample_time": datetime.now().strftime("%H:%M:%S"),
                    }
                    app.config["CUPSTONE_SENSOR_SAMPLE"] = latest_sample

    def add_sensor_data(sender, template, context, **kwargs):
        if template.name == "index.html":
            context.update(latest_sample)

    before_render_template.connect(add_sensor_data, app)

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