from io import BytesIO
from os import fstat
from pathlib import Path
import sys

from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, url_for

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "on-device-codebase"))
from roast_profiles import (
    CATEGORIES, FIELDS, RANGES, ROAST_LEVELS, TEMPERATURE_STEP, VIENNA_WARNING,
    create_profile, is_preset, profile_catalog, read_profile, update_profile, validate_metadata,
)
from sensor_logging import CsvRecorder
from settings_editor import GROUPS

app = Flask(__name__)
DATA_DIR = ROOT / "data"


@app.url_defaults
def version_static_assets(endpoint, values):
    # A changed asset gets a new URL so browsers do not reuse an older copy.
    if endpoint != "static" or not values.get("filename", "").endswith((".css", ".js")):
        return
    try:
        modified = (Path(app.static_folder) / values["filename"]).stat().st_mtime_ns
    except OSError:
        return
    values.setdefault("v", str(modified))


def current_sensor_sample():
    source = app.config.get("CUPSTONE_SENSOR_SOURCE")
    return source() if source else app.config.get("CUPSTONE_SENSOR_SAMPLE", {})


recorder = CsvRecorder(
    current_sensor_sample, lambda: Path(app.config.get("CUPSTONE_DATA_DIR", DATA_DIR)),
)
app.extensions["csv_recorder"] = recorder


@app.route("/api/recording", methods=["GET", "POST"])
def recording():
    try:
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                abort(403)
            payload = request.get_json()
            if not isinstance(payload, dict):
                return jsonify(error="Choose start or stop."), 400
            action = payload.get("action")
            if action == "start":
                state = recorder.start()
            elif action == "stop":
                state = recorder.stop()
            else:
                return jsonify(error="Choose start or stop."), 400
        else:
            state = recorder.status()
    except (OSError, RuntimeError):
        app.logger.exception("Could not change manual recording")
        return jsonify(error="Could not change recording. Check available storage and try again."), 500
    state["download_url"] = url_for("download_csv", filename=state["filename"]) if state["filename"] else None
    response = jsonify(state)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/")
def index():
    # Supply current settings using PIDCon's refpt, kp, ki, and kd fields.
    # Set pid_action to the URL of the device's settings POST handler.
    pid = {}
    pid_action = None

    return render_template(
        "index.html", sensor_sample=current_sensor_sample(), pid=pid, pid_action=pid_action, roast_profiles=profile_catalog(),
    )


@app.route("/api/roast", methods=["GET", "POST"])
def roast_control():
    controller = app.config.get("CUPSTONE_ROASTER")
    if controller is None:
        return jsonify(state="unavailable", message="Start the on-device app to use roast controls."), 503
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if origin and origin != request.host_url.rstrip("/"):
            abort(403)
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="Choose a roast command."), 400
        try:
            if data.get("action") == "select":
                profile_id = data.get("profile_id")
                controller.select_profile(profile_id, read_profile(profile_id))
            else:
                controller.command(data.get("action"))
        except (ValueError, FileNotFoundError, TypeError) as error:
            return jsonify(error=str(error)), 400
    response = jsonify(controller.status())
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/debug")
def debug_page():
    return render_template("debug.html", setting_groups=GROUPS)


@app.route("/api/roaster-settings", methods=["GET", "POST"])
def roaster_settings():
    controller = app.config.get("CUPSTONE_ROASTER")
    if controller is None:
        return jsonify(error="Start the on-device app to edit roaster settings."), 503
    try:
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                abort(403)
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return jsonify(error="Supply the settings and their revision."), 400
            if data.get("action") == "toggle_sensors":
                controller.toggle_sensors()
                result = controller.settings_status()
            else:
                result = controller.save_settings(data.get("settings"), data.get("revision"))
        else:
            result = controller.settings_status()
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except (OSError, KeyError, TypeError):
        app.logger.exception("Could not read or save roaster settings")
        return jsonify(error="Could not read or save settings. Check the JSON file and file permissions."), 500
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/sensors")
def sensors_page():
    return render_template("sensors.html", sensor_sample=current_sensor_sample())


@app.get("/profiles")
def profiles_page():
    return render_template("profiles.html", profiles=profile_catalog(), categories=CATEGORIES)


@app.get("/data")
def data_page():
    data_dir = Path(app.config.get("CUPSTONE_DATA_DIR", DATA_DIR))
    csv_files = [
        {"name": path.name, "url": url_for("download_csv", filename=path.name)}
        for path in sorted(data_dir.glob("*.csv"), reverse=True)
        if path.is_file() and not path.is_symlink()
    ]
    return render_template("data.html", csv_files=csv_files)


@app.get("/install")
def install_page():
    return render_template("install.html")


@app.route("/profiles/new", methods=["GET", "POST"])
def new_profile():
    return profile_editor()


@app.route("/profiles/<profile_id>", methods=["GET", "POST"])
def edit_profile(profile_id):
    return profile_editor(profile_id)


def profile_editor(profile_id=None):
    source_id = request.args.get("source")
    if request.args.get("base") == "scratch":
        source_id = None
    if profile_id and is_preset(profile_id):
        source_id = profile_id
        profile_id = None
    is_new = profile_id is None
    try:
        if profile_id:
            profile = read_profile(profile_id)
        elif source_id:
            original = read_profile(source_id)
            profile = {
                **original, "name": (original["name"][:75] + " copy"),
                "metadata": {**original["metadata"], "category": "user", "generic": False, "source_id": source_id},
            }
        else:
            profile = {
                "name": "", "dose_g": 20,
                "points": [
                    {"time_s": 0, "inlet_c": 0, "fan_percent": 0},
                    {"time_s": 300, "inlet_c": 0, "fan_percent": 0},
                ],
                "metadata": validate_metadata(),
            }
    except FileNotFoundError:
        abort(404)
    except (ValueError, KeyError, TypeError):
        abort(400, description="This profile could not be loaded.")

    error = None
    status = 200
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if origin and origin != request.host_url.rstrip("/"):
            abort(403)
        fields = [request.form.getlist(field) for field in FIELDS]
        if len({len(values) for values in fields}) != 1:
            abort(400, description="Each point needs time, inlet temperature and fan output.")
        metadata = dict(profile["metadata"])
        metadata.update(category="user", generic=False)
        for key in ("roast_level", "bean", "notes"):
            metadata[key] = request.form.get(key, metadata[key])
        profile = {
            "name": request.form.get("name", ""), "dose_g": request.form.get("dose_g", ""),
            "points": [dict(zip(FIELDS, values)) for values in zip(*fields)],
            "metadata": metadata,
        }
        try:
            dose = int(profile["dose_g"])
            points = [
                {"time_s": int(point["time_s"]), "inlet_c": float(point["inlet_c"]),
                 "fan_percent": int(point["fan_percent"])}
                for point in profile["points"]
            ]
            if is_new:
                saved_id = create_profile(dose, points, name=profile["name"], metadata=metadata)
            else:
                update_profile(profile_id, profile["name"], dose, points, metadata=metadata)
                saved_id = profile_id
        except ValueError as exc:
            error, status = str(exc), 400
        except OSError:
            app.logger.exception("Could not save roast profile")
            error, status = "Could not save the profile. Try again.", 500
        else:
            return redirect(url_for("edit_profile", profile_id=saved_id, saved=1), code=303)

    return render_template(
        "profile.html", profile=profile, limits=RANGES, temperature_step=TEMPERATURE_STEP,
        categories=CATEGORIES, roast_levels=ROAST_LEVELS, vienna_warning=VIENNA_WARNING,
        profiles=profile_catalog(), source_id=source_id, is_new=is_new,
        error=error, saved=request.method == "GET" and request.args.get("saved") == "1",
    ), status


@app.route("/api/sensors")
def sensor_readings():
    return jsonify(current_sensor_sample())


@app.route("/data/<filename>")
def download_csv(filename):
    path = Path(app.config.get("CUPSTONE_DATA_DIR", DATA_DIR)) / filename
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
    try:
        app.run(host="0.0.0.0", port=5000, debug=True)
    finally:
        recorder.stop()
