# Field labels for the debug page. Validation stays in roaster.py.
from hashlib import sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

RESTART_KEYS = ("hardware_enabled", "heater_pin", "heater_active_high", "fan_pin", "fan_pwm_hz", "outlet_cs_pin")
GROUPS = {
    "PID": [
        ("kp", "Proportional gain Kp", "Heat response per degree of inlet error.", 0, None, "any"),
        ("ki", "Integral gain Ki", "Corrects accumulated inlet error over time.", 0, None, "any"),
        ("kd", "Derivative gain Kd", "Responds to changes in measured inlet temperature.", 0, None, "any"),
    ],
    "Heater and airflow": [
        ("heater_max_percent", "Maximum heater demand (%)", "Upper limit on PID demand.", 0.1, 100, "any"),
        ("relay_window_s", "Mechanical relay window (s)", "Positive duty window; must fit the minimum pulse and off gap.", None, None, "any"),
        ("relay_min_pulse_s", "Minimum relay pulse / off gap (s)", "At least 2 seconds and no more than half the window.", 2, None, "any"),
        ("fan_min_percent", "Minimum roast airflow command (%)", "Profiles below this command are rejected. This is not measured airflow.", 0.1, 100, "any"),
        ("preflow_s", "Fan preflow (s)", "Fan lead time before heating starts.", 0.1, None, "any"),
    ],
    "Temperature and timing limits": [
        ("max_inlet_c", "Inlet limit (°C)", "Cuts heat and starts fault cooling.", 1, 500, "any"),
        ("max_exhaust_c", "Exhaust limit (°C)", "Cuts heat and starts fault cooling.", 1, 500, "any"),
        ("sensor_timeout_s", "Maximum control loop delay (s)", "A stalled control loop faults separately from missed sensor readings.", 1.1, 10, "any"),
        ("sensor_grace_s", "Thermocouple recovery window (s)", "Hold the last duty if inlet data is missing. Fault if either probe has no valid data for longer than this.", 2, 10, "any"),
        ("max_roast_s", "Maximum roast duration (s)", "Hard limit including the estimated-temperature extension.", 1, 3600, "any"),
    ],
    "Cooling": [
        ("cool_below_c", "Both probes below (°C)", "Air-temperature threshold; verify against actual beans and chamber.", 1, 60, "any"),
        ("cool_hold_s", "Stable cooling period (s)", "Valid time below the threshold. Brief dropouts pause this timer; warm readings reset it.", 1, None, "any"),
        ("cool_min_s", "Minimum fan cooling time (s)", "Fan runs for at least this long.", 1, None, "any"),
    ],
    "Thermocouple smoothing": [
        ("kalman_process_variance", "Kalman process variance (°C²/s)", "Higher values follow real temperature changes faster with less smoothing.", 0.000001, 10000, "any"),
        ("kalman_measurement_variance", "Kalman measurement variance (°C²)", "Higher values smooth more but add lag. Tune from measured noise.", 0.000001, 10000, "any"),
    ],
    "GPIO and output setup": [
        ("hardware_enabled", "Enable physical heater and fan outputs", "Restart required. Finish wiring and commissioning first.", None, None, "bool"),
        ("heater_pin", "Heater control BCM GPIO", "Normally GPIO16, physical pin 36. Restart required.", 0, 27, 1),
        ("heater_active_high", "Heater control is active-high", "Matches the FeatherWing. Verify with heater power disconnected. Restart required.", None, None, "bool"),
        ("fan_pin", "Fan signal BCM GPIO", "Normally GPIO12, physical pin 32. Restart required.", 0, 27, 1),
        ("fan_pwm_hz", "Fan PWM frequency (Hz)", "Trial setting; confirm compatibility with the motor. Restart required.", 1, 20000, "any"),
        ("outlet_cs_pin", "Exhaust chip-select BCM GPIO", "Normally GPIO6, physical pin 31. Restart required.", 0, 27, 1),
    ],
    "Calibrated bean estimate": [
        ("estimate_enabled", "Enable calibrated bean-temperature estimate", "Requires experimental calibration and an estimated_end_c value in the profile metadata.", None, None, "bool"),
        ("estimate_inlet_gain", "Inlet coefficient", "Multiplier for inlet temperature in the fitted model.", None, None, "any"),
        ("estimate_exhaust_gain", "Exhaust coefficient", "Multiplier for exhaust temperature in the fitted model.", None, None, "any"),
        ("estimate_bias_c", "Estimate offset (°C)", "Constant offset in the fitted model.", None, None, "any"),
        ("estimate_tau_s", "Estimate filter time constant (s)", "Larger values produce a slower estimate.", 0.1, None, "any"),
        ("max_time_offset_s", "Maximum roast end correction (± seconds)", "Hard upper bound of 15 seconds. No correction without calibration and a profile endpoint.", 0, 15, "any"),
    ],
}
FIELDS = {field[0]: field for fields in GROUPS.values() for field in fields}


def read_document(path):
    content = Path(path).read_bytes()
    return json.loads(content), sha256(content).hexdigest()


def write_document(path, settings):
    path = Path(path)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(settings, output, indent=2, allow_nan=False)
            output.write("\n")
            output.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
