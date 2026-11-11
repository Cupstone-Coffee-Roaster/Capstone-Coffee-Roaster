from flask import Flask, render_template, jsonify

app = Flask(__name__)


@app.route("/")
def index():
    # Replace these defaults with the latest thermocouple sample and timestamp.
    temperature_c = None
    sample_time = None

    # Supply current settings using PIDCon's refpt, kp, ki, and kd fields.
    # Set pid_action to the URL of the device's settings POST handler.
    pid = {}
    pid_action = None

    # Provide a name and download URL for each CSV exposed by the device.
    csv_files = []

    return render_template(
        "index.html",
        temperature_c=temperature_c,
        sample_time=sample_time,
        pid=pid,
        pid_action=pid_action,
        csv_files=csv_files,
    )

@app.route("/api/sensors")
def sensor_readings():
    return jsonify(app.config.get("CUPSTONE_SENSOR_SAMPLE", {}))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
