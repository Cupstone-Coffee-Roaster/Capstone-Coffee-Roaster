from io import BytesIO
from os import fstat
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, send_file, url_for

app = Flask(__name__)
DATA_DIR = Path(__file__).resolve().parents[1] / "data"


@app.route("/")
def index():
    # Supply current settings using PIDCon's refpt, kp, ki, and kd fields.
    # Set pid_action to the URL of the device's settings POST handler.
    pid = {}
    pid_action = None

    csv_files = [
        {"name": path.name, "url": url_for("download_csv", filename=path.name)}
        for path in sorted(DATA_DIR.glob("*.csv"), reverse=True)
        if path.is_file() and not path.is_symlink()
    ]

    return render_template(
        "index.html",
        sensor_sample=app.config.get("CUPSTONE_SENSOR_SAMPLE", {}),
        pid=pid,
        pid_action=pid_action,
        csv_files=csv_files,
    )


@app.route("/api/sensors")
def sensor_readings():
    return jsonify(app.config.get("CUPSTONE_SENSOR_SAMPLE", {}))


@app.route("/data/<filename>")
def download_csv(filename):
    path = DATA_DIR / filename
    if path.suffix != ".csv" or path.is_symlink() or not path.is_file():
        abort(404)

    # Take a fixed-size snapshot so an active log can keep growing during download.
    try:
        with path.open("rb") as log:
            snapshot = log.read(fstat(log.fileno()).st_size)
    except FileNotFoundError:
        abort(404)

    complete_rows = snapshot.rfind(b"\n") + 1
    return send_file(
        BytesIO(snapshot[:complete_rows]),
        mimetype="text/csv",
        as_attachment=True,
        download_name=filename,
        max_age=0,
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
