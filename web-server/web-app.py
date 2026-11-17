from io import BytesIO
from os import fstat
from pathlib import Path
import sys

from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, url_for

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from roast_profiles import FIELDS, RANGES, TEMPERATURE_STEP, list_profiles, read_profile, update_profile

app = Flask(__name__)
DATA_DIR = ROOT / "data"


def current_sensor_sample():
    source = app.config.get("CUPSTONE_SENSOR_SOURCE")
    return source() if source else app.config.get("CUPSTONE_SENSOR_SAMPLE", {})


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
        sensor_sample=current_sensor_sample(),
        pid=pid,
        pid_action=pid_action,
        csv_files=csv_files,
        profiles=list_profiles(),
    )


@app.route("/profiles/<profile_id>", methods=["GET", "POST"])
def edit_profile(profile_id):
    try:
        profile = read_profile(profile_id)
    except FileNotFoundError:
        abort(404)

    error = None
    status = 200
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if origin and origin != request.host_url.rstrip("/"):
            abort(403)
        fields = [request.form.getlist(field) for field in FIELDS]
        if any(len(values) != len(profile["points"]) for values in fields):
            abort(400)
        profile = {
            "name": request.form.get("name", ""),
            "dose_g": request.form.get("dose_g", ""),
            "points": [dict(zip(FIELDS, values)) for values in zip(*fields)],
        }
        try:
            dose = int(profile["dose_g"])
            points = [
                {"time_s": int(point["time_s"]), "inlet_c": float(point["inlet_c"]),
                 "fan_percent": int(point["fan_percent"])}
                for point in profile["points"]
            ]
        except ValueError:
            error, status = "Use whole numbers for dose, time and fan. Enter a number for temperature.", 400
        else:
            try:
                update_profile(profile_id, profile["name"], dose, points)
            except ValueError as exc:
                error, status = str(exc), 400
            except OSError:
                app.logger.exception("Could not save profile %s", profile_id)
                error, status = "Could not save the profile. Try again.", 500
            else:
                return redirect(url_for("edit_profile", profile_id=profile_id, saved=1), code=303)

    return render_template(
        "profile.html", profile=profile, limits=RANGES, temperature_step=TEMPERATURE_STEP, error=error,
        saved=request.method == "GET" and request.args.get("saved") == "1",
    ), status


@app.route("/api/sensors")
def sensor_readings():
    return jsonify(current_sensor_sample())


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
