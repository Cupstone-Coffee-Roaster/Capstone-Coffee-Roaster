# Run the roast independently of the display and web request threads.
import json
from math import isfinite, floor
from pathlib import Path
from threading import Event, RLock, Thread
from time import monotonic, time
from datetime import datetime, timezone

from roast_profiles import validate_profile
from settings_editor import FIELDS, RESTART_KEYS, read_document, write_document
from temperature_filter import TemperatureFilter

SETTINGS_PATH = Path(__file__).with_name("roaster_settings.json")
SENSOR_DEFAULTS = {"sensor_grace_s": 5, "kalman_process_variance": 1.0, "kalman_measurement_variance": 1.0}


def load_settings(path=None):
    return validate_settings(json.loads(Path(path or SETTINGS_PATH).read_text()))


def validate_settings(settings):
    if not isinstance(settings, dict):
        raise ValueError("Supply every known roaster setting, with no extra fields.")
    settings = dict(settings)
    # Older settings files can load without discarding the user's adjustments.
    settings.pop("cool_difference_c", None)
    for key, value in SENSOR_DEFAULTS.items():
        settings.setdefault(key, value)
    if set(settings) != set(FIELDS):
        raise ValueError("Supply every known roaster setting, with no extra fields.")
    numeric = [key for key in settings if key not in ("hardware_enabled", "heater_active_high", "estimate_enabled")]
    if any(isinstance(settings[k], bool) or not isinstance(settings[k], (int, float)) or not isfinite(settings[k]) for k in numeric):
        raise ValueError("Roaster settings must contain finite numbers.")
    for key, (_, label, _, low, high, step) in FIELDS.items():
        value = settings[key]
        if step != "bool" and ((low is not None and value < low) or (high is not None and value > high)):
            raise ValueError(f"{label} is outside its allowed range.")
        if step == 1 and value % 1:
            raise ValueError(f"{label} must be a whole GPIO number.")
    if settings["relay_window_s"] <= 0:
        raise ValueError("Relay window must be positive.")
    if not 2 <= settings["relay_min_pulse_s"] <= settings["relay_window_s"] / 2:
        raise ValueError("Relay pulse/off gap must be at least 2 seconds and no more than half the window.")
    if not 0 < settings["heater_max_percent"] <= 100 or not 0 < settings["fan_min_percent"] <= 100:
        raise ValueError("Output limits must be between 0 and 100 percent.")
    for key in ("preflow_s", "sensor_timeout_s", "cool_hold_s", "cool_min_s", "max_roast_s", "estimate_tau_s", "fan_pwm_hz"):
        if settings[key] <= 0:
            raise ValueError(f"{key} must be positive.")
    if not 0 <= settings["max_time_offset_s"] <= 15:
        raise ValueError("The roast time offset must be between 0 and 15 seconds.")
    if not 0 < settings["cool_below_c"] < min(settings["max_inlet_c"], settings["max_exhaust_c"]):
        raise ValueError("Cooling must finish below the temperature limits.")
    if any(settings[k] < 0 for k in ("kp", "ki", "kd")):
        raise ValueError("PID gains cannot be negative.")
    for key in ("hardware_enabled", "heater_active_high", "estimate_enabled"):
        if not isinstance(settings[key], bool):
            raise ValueError(f"{key} must be true or false.")
    pins = [settings[k] for k in ("heater_pin", "fan_pin", "outlet_cs_pin")]
    if any(p % 1 or not 0 <= p <= 27 or p in (0, 1, 2, 3, 5, 7, 8, 9, 10, 11, 17, 18, 22, 24, 25, 27) for p in pins) or len(set(pins)) != 3:
        raise ValueError("Output and outlet pins must be distinct, unused BCM GPIOs.")
    settings = dict(settings)
    for key in ("heater_pin", "fan_pin", "outlet_cs_pin"):
        settings[key] = int(settings[key])
    return settings


class PID:
    def __init__(self, kp, ki, kd, limit):
        self.kp, self.ki, self.kd, self.limit = kp, ki, kd, limit
        self.integral = 0.0
        self.previous = None

    def update(self, target, measured, dt):
        error = target - measured
        # Differentiate the measurement to avoid a kick when the target changes.
        derivative = 0 if self.previous is None else -(measured - self.previous) / dt
        candidate = self.integral + self.ki * error * dt
        raw = self.kp * error + candidate + self.kd * derivative
        if 0 <= raw <= self.limit or (raw > self.limit and error < 0) or (raw < 0 and error > 0):
            self.integral = candidate
        self.previous = measured
        return max(0, min(self.limit, self.kp * error + self.integral + self.kd * derivative))


class Outputs:
    def __init__(self, settings, simulate=False):
        self.simulated = simulate
        self.heater = self.fan = None
        self.heater_on = False
        self.fan_percent = 0
        self.ready = simulate or settings["hardware_enabled"]
        if settings["hardware_enabled"] and not simulate:
            from gpiozero import DigitalOutputDevice, PWMOutputDevice
            self.heater = DigitalOutputDevice(settings["heater_pin"], active_high=settings["heater_active_high"], initial_value=False)
            try:
                self.fan = PWMOutputDevice(settings["fan_pin"], initial_value=0, frequency=settings["fan_pwm_hz"])
            except BaseException:
                self.heater.close()
                raise

    def set(self, heater, fan):
        # Remove heat before changing airflow. Apply airflow before enabling heat.
        if self.heater is not None and not heater:
            self.heater.off()
        self.heater_on = bool(heater) if self.ready else False
        self.fan_percent = fan if self.ready else 0
        if self.fan is not None:
            self.fan.value = fan / 100
        if self.heater is not None and heater:
            self.heater.on()

    def close(self):
        try:
            self.set(False, 0)
        finally:
            if self.heater is not None:
                self.heater.close()
            if self.fan is not None:
                self.fan.close()


class Roaster:
    def __init__(self, sensors, settings, outputs, clock=monotonic, log_dir=None, settings_path=None):
        self.sensors, self.cfg, self.outputs, self.clock = sensors, settings, outputs, clock
        self.settings_path = Path(settings_path or SETTINGS_PATH)
        self.restart_pending = []
        self.lock = RLock()
        self.quit = Event()
        self.thread = None
        self.state = "idle"
        self.doom_active = False
        self.message = "Select a profile to begin."
        self.profile = None
        self.profile_id = None
        self.started = self.cool_started = None
        self.elapsed = self.duty = self.target = self.offset = 0
        self.stage = 0
        self.inlet = self.exhaust = self.estimate = None
        self.raw_inlet = self.raw_exhaust = None
        self.filters = [TemperatureFilter(), TemperatureFilter()]
        self.probe_last_read = [None, None]
        self.sensor_sample = dict(sensors.sample)
        self.sensor_waiting = False
        self.cool_held_s = 0.0
        self.cool_last_check = None
        self.last_read = None
        self.next_poll = 0
        self.last_tick = self.clock()
        self.read_dt = 1.0
        self.window = None
        self.pulse = 0
        self.first_cracks = []
        self.session = None
        self.log_dir = log_dir

    @property
    def active(self):
        return self.state in ("roasting", "cooling", "fault")

    def __enter__(self):
        self.thread = Thread(target=self._run, name="Roast controller", daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.quit.set()
        try:
            self.outputs.set(False, 0)
        finally:
            if self.thread:
                self.thread.join(timeout=3)
            self.outputs.close()

    def _run(self):
        try:
            while not self.quit.is_set():
                self.tick()
                self.quit.wait(0.1)
        except Exception as error:
            with self.lock:
                self.state = "fault"
                self.message = f"Control loop stopped: {error}. Switch off heater power."
                self.duty = 0
                self.outputs.set(False, 100)

    def settings_status(self):
        with self.lock:
            saved, revision = read_document(self.settings_path)
            saved = validate_settings(saved)
            pending = [key for key in RESTART_KEYS if saved[key] != self.cfg[key]]
            return {"saved": saved, "active": dict(self.cfg), "revision": revision,
                "restart_pending": pending, "editable": self.state in ("idle", "complete"),
                "simulated": self.outputs.simulated,
                "worker_alive": self.thread.is_alive() if self.thread else False,
                "sample_age_s": round(self.clock() - self.last_read, 2) if self.last_read is not None else None,
                "sensors_enabled": self.sensors.enabled}

    def save_settings(self, settings, revision):
        with self.lock:
            if self.state not in ("idle", "complete"):
                raise ValueError("Settings can only change while idle or fully cooled.")
            settings = validate_settings(settings)
            _, current_revision = read_document(self.settings_path)
            if not revision or revision != current_revision:
                raise ValueError("Settings changed since this page loaded. Reload saved settings first.")
            write_document(self.settings_path, settings)
            if any(settings[key] != self.cfg[key] for key in ("kalman_process_variance", "kalman_measurement_variance")):
                for temperature_filter in self.filters:
                    temperature_filter.reset()
            # GPIO devices are constructed at startup; never rewire them live.
            for key in settings:
                if key not in RESTART_KEYS:
                    self.cfg[key] = settings[key]
            self.restart_pending = [key for key in RESTART_KEYS if settings[key] != self.cfg[key]]
            return self.settings_status()

    def select_profile(self, profile_id, profile):
        with self.lock:
            if self.active or self.state == "estop":
                raise ValueError("Finish cooling or reset the stop before changing profiles.")
            profile = validate_profile(profile["name"], profile["dose_g"], profile["points"], profile.get("metadata"))
            self.profile, self.profile_id = profile, profile_id
            self.state, self.message = "idle", "Profile selected. Ready to begin."
            self.started = self.cool_started = self.session = None
            self.elapsed = self.duty = self.target = self.offset = 0
            self.stage = 0
            self.estimate = None
            self.first_cracks = []
            self.cool_held_s, self.cool_last_check = 0.0, None
            self.window, self.pulse = None, 0
            self.sensor_waiting = False
            self.outputs.set(False, 0)

    def toggle_sensors(self):
        with self.lock:
            if self.active or self.state == "estop":
                raise ValueError("Sensors remain enabled during a roast or stop.")
            self.sensors.toggle()
            self.probe_last_read = [None, None]
            self.last_read = None
            self.inlet = self.exhaust = self.raw_inlet = self.raw_exhaust = None
            self.sensor_sample = dict(self.sensors.sample)
            for temperature_filter in self.filters:
                temperature_filter.reset()

    def command(self, action):
        with self.lock:
            now = self.clock()
            if action == "estop":
                self.state, self.message = "estop", "E-STOP latched. Heat and fan off. Chamber may be hot."
                self.duty = 0
                self.outputs.set(False, 0)
                self._save()
            elif action == "stop":
                if self.state in ("roasting", "fault", "cooling"):
                    if self.state != "cooling":
                        self._cool(now, "Roast stopped. Cooling.")
            elif action == "first_crack":
                if self.state != "roasting":
                    raise ValueError("First crack can only be marked while roasting.")
                self.first_cracks.append(round(self.elapsed, 1))
                self._save()
            elif action == "acknowledge":
                if self.state != "complete":
                    raise ValueError("Cooling must finish before returning to idle.")
                self.state, self.message = "idle", "Select a profile to begin."
            elif action == "reset":
                if self.state not in ("estop", "fault", "complete"):
                    raise ValueError("There is no stop to reset.")
                # Reset never resumes heating. Unknown temperatures require cooling.
                self._cool(now, "Reset acknowledged. Checking cooling.")
            elif action == "start":
                if self.doom_active:
                    raise ValueError("Exit DOOM before starting a roast.")
                if self.state not in ("idle", "complete") or not self.profile:
                    raise ValueError("Select a profile while the roaster is idle.")
                if self.restart_pending:
                    raise ValueError("Restart the app to apply the saved output settings before roasting.")
                if not self.outputs.ready:
                    raise ValueError("Hardware output is disabled.")
                if not self.sensors.enabled:
                    self.sensors.toggle()
                self._poll(now)
                if not self._healthy(now):
                    raise ValueError("Two healthy thermocouples are required to start.")
                if self.raw_inlet >= self.cfg["max_inlet_c"] or self.raw_exhaust >= self.cfg["max_exhaust_c"]:
                    raise ValueError("Temperatures exceed the configured limits.")
                for point in self.profile["points"]:
                    if point["fan_percent"] < self.cfg["fan_min_percent"] or point["inlet_c"] >= self.cfg["max_inlet_c"]:
                        raise ValueError("Profile exceeds the inlet limit or uses too little airflow.")
                end = self.profile["metadata"].get("estimated_end_c")
                if end is not None and (isinstance(end, bool) or not isinstance(end, (int, float)) or not isfinite(end) or not 0 < end < 300):
                    raise ValueError("Invalid estimated bean endpoint.")
                self.state, self.message = "roasting", "Fan preflow, then inlet PID control."
                self.started = now + self.cfg["preflow_s"]
                self.elapsed = self.duty = self.offset = 0
                self.estimate = None
                self.first_cracks = []
                self.session = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
                self.pid = PID(self.cfg["kp"], self.cfg["ki"], self.cfg["kd"], self.cfg["heater_max_percent"])
                self.window = None
                self.outputs.set(False, self.profile["points"][0]["fan_percent"])
            else:
                raise ValueError("Unknown roast command.")

    def _poll(self, now):
        self.next_poll = now + 1
        try:
            self.sensors.poll()
            sample = self.sensors.sample
        except Exception as error:
            sample = {"timestamp_ms": round(time() * 1000), "enabled": self.sensors.enabled,
                "thermocouples": [{"name": name, "error": str(error) or "Sensor read failed"} for name in ("Inlet", "Exhaust")]}
        if not isinstance(sample, dict):
            sample = {"timestamp_ms": round(time() * 1000), "enabled": self.sensors.enabled}
        readings = sample.get("thermocouples", [])
        if not isinstance(readings, (list, tuple)):
            readings = []
        raw_values, values, probes = [], [], []
        for index in range(2):
            probe = dict(readings[index]) if index < len(readings) and isinstance(readings[index], dict) else {}
            probe.setdefault("name", ("Inlet", "Exhaust")[index])
            value = probe.get("temperature_c")
            numeric = not isinstance(value, bool) and isinstance(value, (int, float)) and isfinite(value)
            raw = value if numeric and not probe.get("error") and self.sensors.enabled else None
            valid = raw is not None and -20 <= raw <= 500
            raw_values.append(raw)
            if valid:
                previous = self.probe_last_read[index]
                dt = max(0.001, now - previous) if previous is not None else 1.0
                if previous is None or dt >= self.cfg["sensor_grace_s"]:
                    self.filters[index].reset()
                value = self.filters[index].update(raw, dt, self.cfg["kalman_process_variance"], self.cfg["kalman_measurement_variance"])
                self.probe_last_read[index] = now
                if index == 0:
                    # Missing inlet time must not accumulate extra PID demand.
                    self.read_dt = min(1.0, dt)
                probe.update(raw_temperature_c=raw, temperature_c=value, temperature_f=value * 9 / 5 + 32)
            else:
                value = None
                probe.pop("temperature_c", None)
                probe.pop("temperature_f", None)
                probe.pop("raw_temperature_c", None)
                probe["error"] = probe.get("error") or "Invalid or missing temperature"
            values.append(value)
            probes.append(probe)
        self.raw_inlet, self.raw_exhaust = raw_values
        self.inlet, self.exhaust = values
        if None not in values:
            self.last_read = now
        primary = {key: value for key, value in probes[0].items() if key != "name"}
        self.sensor_sample = {key: value for key, value in sample.items() if key not in ("temperature_c", "temperature_f", "raw_temperature_c", "error")}
        self.sensor_sample.update(thermocouples=probes, **primary)

    def _healthy(self, now):
        return self.sensors.enabled and None not in (self.inlet, self.exhaust) and self.last_read is not None and 0 <= now - self.last_read <= self.cfg["sensor_timeout_s"]

    def _cool(self, now, message):
        if self.started is not None and self.state == "roasting":
            self.offset = round(self.elapsed - self.profile["points"][-1]["time_s"], 1)
        self.state, self.message = "cooling", message
        self.cool_started, self.duty = now, 0
        self.cool_held_s, self.cool_last_check = 0.0, None
        self.outputs.set(False, 100)
        self._save()

    def _drive_roast(self, now):
        fan = self.profile["points"][self.stage]["fan_percent"]
        if now < self.started:
            self.outputs.set(False, fan)
            return
        # Keep normal relay timing even when the latest inlet reading is missing.
        window = floor(self.elapsed / self.cfg["relay_window_s"])
        if window != self.window:
            self.window = window
            pulse = self.cfg["relay_window_s"] * self.duty / 100
            minimum = self.cfg["relay_min_pulse_s"]
            self.pulse = 0 if pulse < minimum else min(pulse, self.cfg["relay_window_s"] - minimum)
        measured = self.filters[0].value
        if measured is None or measured >= self.target:
            self.pulse = 0
        heater = self.elapsed % self.cfg["relay_window_s"] < self.pulse
        self.outputs.set(heater, fan)

    def _save(self):
        if self.log_dir is None or self.session is None:
            return
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            target = self.log_dir / f"{self.session}.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(json.dumps({"profile_id": self.profile_id, "profile": self.profile, "state": self.state,
                "elapsed_s": self.elapsed, "time_offset_s": self.offset, "first_crack_s": self.first_cracks}, indent=2))
            temporary.replace(target)
        except OSError as error:
            self.message += f" Session notes could not be saved: {error}"

    def tick(self):
        with self.lock:
            if self.quit.is_set():
                return
            now = self.clock()
            if self.active and now - self.last_tick > self.cfg["sensor_timeout_s"]:
                self.state, self.message, self.duty = "fault", "Control update overdue. Heater off; fan at full speed.", 0
                self.outputs.set(False, 100)
            self.last_tick = now
            fresh = False
            if self.sensors.enabled and now >= self.next_poll:
                self._poll(now)
                fresh = True
            if self.quit.is_set():
                return
            if self.state in ("idle", "complete", "estop"):
                self.outputs.set(False, 0)
                return
            # Check the raw values before any smoothing or dropout handling.
            if any(value is not None and value >= limit for value, limit in (
                (self.raw_inlet, self.cfg["max_inlet_c"]), (self.raw_exhaust, self.cfg["max_exhaust_c"]))):
                self.state, self.message, self.duty = "fault", "Temperature limit reached. Heater off; fan at full speed.", 0
                self.outputs.set(False, 100)
                return
            if self.state == "fault":
                self.outputs.set(False, 100)
                return
            if self.state == "roasting":
                self.elapsed = max(0, now - self.started)
                points = self.profile["points"]
                self.stage = 0
                for index, point in enumerate(points):
                    if point["time_s"] <= self.elapsed:
                        self.stage = index
                point = points[self.stage]
                following = points[min(self.stage + 1, len(points) - 1)]
                fraction = 0 if following is point else min(1, (self.elapsed - point["time_s"]) / (following["time_s"] - point["time_s"]))
                self.target = point["inlet_c"] + fraction * (following["inlet_c"] - point["inlet_c"])
                duration = points[-1]["time_s"]
                bound = min(self.cfg["max_time_offset_s"], duration / 4)
                endpoint = self.profile["metadata"].get("estimated_end_c")
                calibrated = self.cfg["estimate_enabled"] and endpoint is not None
                if self.elapsed >= self.cfg["max_roast_s"] or self.elapsed >= duration + (bound if calibrated else 0):
                    self._cool(now, "Roast finished. Cooling.")
            if not self._healthy(now):
                self.sensor_waiting = True
                self.cool_last_check = None
                if any(value is not None and value > self.cfg["cool_below_c"] for value in (self.raw_inlet, self.raw_exhaust, self.inlet, self.exhaust)):
                    self.cool_held_s = 0.0
                expired = not self.sensors.enabled or any(last is None or now - last > self.cfg["sensor_grace_s"] for last in self.probe_last_read)
                if expired:
                    self.state, self.message, self.duty = "fault", "Thermocouple timeout. Heater off; fan at full speed.", 0
                    self.outputs.set(False, 100)
                elif self.state == "roasting":
                    if self.inlet is None:
                        self.pid.previous = None
                        self.message = "Sensor retry: holding duty."
                    else:
                        self.message = "Sensor retry: PID on inlet."
                        if fresh and now >= self.started:
                            self.duty = self.pid.update(self.target, self.inlet, self.read_dt)
                    self._drive_roast(now)
                else:
                    self.message = "Waiting for thermocouples."
                    self.outputs.set(False, 100)
                return
            if self.sensor_waiting:
                self.sensor_waiting = False
                self.message = "Thermocouples recovered." if self.state == "roasting" else "Cooling."
            if self.state == "cooling":
                cool = max(self.inlet, self.exhaust, self.raw_inlet, self.raw_exhaust) <= self.cfg["cool_below_c"]
                if fresh:
                    if cool:
                        if self.cool_last_check is not None:
                            self.cool_held_s += now - self.cool_last_check
                        self.cool_last_check = now
                    else:
                        self.cool_held_s, self.cool_last_check = 0.0, None
                if cool and self.cool_held_s >= self.cfg["cool_hold_s"] and now - self.cool_started >= self.cfg["cool_min_s"]:
                    self.state, self.message = "complete", "Cooling complete."
                    self.outputs.set(False, 0)
                    self._save()
                else:
                    remaining = max(self.cfg["cool_hold_s"] - self.cool_held_s, self.cfg["cool_min_s"] - (now - self.cool_started), 0)
                    self.message = f"Cooling: {remaining:.0f}s remaining." if cool else f"Cooling below {self.cfg['cool_below_c']:g} C."
                    self.outputs.set(False, 100)
                return
            if calibrated and fresh:
                predicted = self.cfg["estimate_inlet_gain"] * self.inlet + self.cfg["estimate_exhaust_gain"] * self.exhaust + self.cfg["estimate_bias_c"]
                self.estimate = predicted if self.estimate is None else self.estimate + (predicted - self.estimate) * self.read_dt / (self.cfg["estimate_tau_s"] + self.read_dt)
            reached = calibrated and self.estimate is not None and self.estimate >= endpoint
            if reached and self.elapsed >= duration - bound:
                self._cool(now, "Roast finished. Cooling.")
                return
            if now < self.started:
                self.outputs.set(False, point["fan_percent"])
                return
            if fresh:
                self.duty = self.pid.update(self.target, self.inlet, self.read_dt)
            self._drive_roast(now)

    def status(self):
        with self.lock:
            now = self.clock()
            cooling = self.state == "cooling"
            return {"state": self.state, "message": self.message, "hardware_ready": self.outputs.ready,
                "profile_id": self.profile_id, "profile_name": self.profile["name"] if self.profile else None,
                "elapsed_s": round(self.elapsed, 1), "duration_s": self.profile["points"][-1]["time_s"] if self.profile else 0,
                "stage": self.stage + 1, "stages": len(self.profile["points"]) if self.profile else 0,
                "target_inlet_c": round(self.target, 1), "inlet_c": self.inlet, "exhaust_c": self.exhaust,
                "raw_inlet_c": self.raw_inlet, "raw_exhaust_c": self.raw_exhaust,
                "sensor_waiting": self.sensor_waiting,
                "probe_age_s": [round(max(0, now - last), 2) if last is not None else None for last in self.probe_last_read],
                "cooling_hold_remaining_s": round(max(0, self.cfg["cool_hold_s"] - self.cool_held_s), 1) if cooling else 0,
                "cooling_min_remaining_s": round(max(0, self.cfg["cool_min_s"] - (now - self.cool_started)), 1) if cooling else 0,
                "estimated_bean_c": round(self.estimate, 1) if self.estimate is not None else None,
                "heater_duty_percent": round(self.duty, 1), "heater_on": self.outputs.heater_on,
                "fan_percent": self.outputs.fan_percent, "first_crack_s": list(self.first_cracks), "time_offset_s": self.offset}

    def sample(self):
        with self.lock:
            status = self.status()
            return {**self.sensor_sample, **{key: status[key] for key in ("fan_percent", "heater_on", "heater_duty_percent", "estimated_bean_c")}, "roast": status}
