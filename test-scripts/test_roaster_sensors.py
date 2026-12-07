# Test sensor recovery and cooling without GPIO or a heating element.
import csv
from io import StringIO
from html.parser import HTMLParser
import json
from pathlib import Path
import runpy
import statistics
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "on-device-codebase"))
from roaster import Outputs, Roaster, SENSOR_DEFAULTS, load_settings, validate_settings
from sensor_logging import COLUMNS, CsvRecorder
from settings_editor import FIELDS, read_document
from temperature_filter import TemperatureFilter


class Sensors:
    def __init__(self):
        self.enabled = True
        self.values = [21.5, 21.5]
        self.error = None
        self.sample = {}
        self.poll()

    def toggle(self):
        self.enabled = not self.enabled

    def poll(self):
        if self.error:
            raise OSError(self.error)
        self.sample = {"enabled": self.enabled, "timestamp_ms": 1000,
            "thermocouples": [{"name": name, "temperature_c": value} if value is not None
                else {"name": name, "error": "Missed reading"}
                for name, value in zip(("Inlet", "Exhaust"), self.values)]}


class SensorTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.cfg = load_settings()
        self.sensors = Sensors()
        self.outputs = Outputs(self.cfg, simulate=True)
        self.roaster = Roaster(self.sensors, self.cfg, self.outputs, clock=lambda: self.now)
        self.roaster.select_profile("test", {"name": "Test", "dose_g": 20, "points": [
            {"time_s": 0, "inlet_c": 150, "fan_percent": 55},
            {"time_s": 120, "inlet_c": 200, "fan_percent": 45}]})

    def advance(self, seconds):
        for _ in range(round(seconds * 10)):
            self.now = round(self.now + 0.1, 3)
            self.roaster.tick()

    def start(self):
        self.roaster.command("start")
        self.advance(4)

    def test_start_enters_roasting_and_keeps_fan_running_through_preflow(self):
        for initial_state in ("idle", "complete"):
            with self.subTest(initial_state=initial_state):
                self.setUp()
                self.roaster.state = initial_state
                self.roaster.command("start")
                status = self.roaster.status()
                self.assertEqual(status["state"], "roasting")
                self.assertEqual(status["fan_percent"], 55)
                self.assertFalse(status["heater_on"])
                self.advance(self.cfg["preflow_s"] - 0.1)
                self.assertEqual(self.roaster.state, "roasting")
                self.assertEqual(self.outputs.fan_percent, 55)
                self.assertFalse(self.outputs.heater_on)
                self.assertEqual(self.roaster.elapsed, 0)
                self.advance(1.1)
                self.assertEqual(self.roaster.state, "roasting")
                self.assertEqual(self.outputs.fan_percent, 55)
                self.assertTrue(self.outputs.heater_on)
                self.assertGreater(self.roaster.elapsed, 0)

    def test_one_bad_read_holds_heat_without_fault(self):
        self.start()
        self.assertTrue(self.outputs.heater_on)
        duty = self.roaster.duty
        self.sensors.values[0] = None
        self.advance(1)
        self.assertEqual(self.roaster.state, "roasting")
        self.assertTrue(self.roaster.sensor_waiting)
        self.assertTrue(self.outputs.heater_on)
        self.assertEqual(self.roaster.duty, duty)
        self.assertEqual(self.outputs.fan_percent, 55)
        self.assertIsNone(self.roaster.inlet)
        self.assertIsNotNone(self.roaster.last_read)

    def test_three_bad_reads_recover_automatically(self):
        self.start()
        self.sensors.values = [None, None]
        self.advance(3)
        self.sensors.values = [21.5, 21.5]
        self.advance(1)
        self.assertEqual(self.roaster.state, "roasting")
        self.assertFalse(self.roaster.sensor_waiting)
        self.assertTrue(self.outputs.heater_on)

    def test_dropouts_preserve_relay_windows_and_off_gaps(self):
        self.start()
        self.advance(26)
        self.assertFalse(self.outputs.heater_on)
        self.sensors.values[0] = None
        self.advance(2)
        self.assertFalse(self.outputs.heater_on)
        self.advance(1)
        self.assertTrue(self.outputs.heater_on)
        self.assertEqual(self.roaster.window, 1)
        self.assertEqual(self.roaster.pulse, 24)
        self.advance(2)
        self.assertTrue(self.outputs.heater_on)
        self.advance(0.1)
        self.assertEqual(self.roaster.state, "fault")
        self.assertFalse(self.outputs.heater_on)

    def test_sustained_failure_latches_and_requires_retry(self):
        self.start()
        self.sensors.values[0] = None
        self.advance(4)
        self.assertEqual(self.roaster.state, "roasting")
        self.advance(1.1)
        self.assertEqual(self.roaster.state, "fault")
        self.assertIn("timeout", self.roaster.message)
        self.assertEqual(self.outputs.fan_percent, 100)
        self.sensors.values[0] = 21.5
        self.advance(2)
        self.assertEqual(self.roaster.state, "fault")
        self.assertFalse(self.outputs.heater_on)
        self.roaster.command("stop")
        self.advance(61)
        self.assertEqual(self.roaster.state, "complete")

    def test_timeout_tracks_each_probe_instead_of_requiring_simultaneous_readings(self):
        self.start()
        for second in range(12):
            self.sensors.values = [None, 21.5] if second % 2 else [21.5, None]
            self.advance(1)
        self.assertEqual(self.roaster.state, "roasting")
        self.assertTrue(all(age <= 1 for age in self.roaster.status()["probe_age_s"]))

    def test_transport_exceptions_can_recover(self):
        self.start()
        self.sensors.error = "SPI read failed"
        self.advance(2)
        self.assertTrue(self.outputs.heater_on)
        self.assertEqual(self.roaster.state, "roasting")
        self.assertIn("SPI read failed", self.roaster.sample()["thermocouples"][0]["error"])
        self.sensors.error = None
        self.advance(1)
        self.assertFalse(self.roaster.sensor_waiting)

    def test_invalid_numbers_are_not_filtered_or_published(self):
        for value in (float("nan"), float("inf"), True, -100):
            self.setUp()
            self.start()
            self.sensors.values[0] = value
            self.advance(1)
            self.assertIsNone(self.roaster.inlet)
            self.assertTrue(self.outputs.heater_on)
            json.dumps(self.roaster.sample(), allow_nan=False)

    def test_start_still_requires_two_valid_probes(self):
        self.sensors.values[1] = None
        with self.assertRaisesRegex(ValueError, "Two healthy"):
            self.roaster.command("start")
        self.assertFalse(self.outputs.heater_on)

    def test_estop_and_stop_override_sensor_wait(self):
        self.start()
        self.sensors.values[0] = None
        self.advance(1)
        self.assertTrue(self.outputs.heater_on)
        self.roaster.command("estop")
        self.advance(1)
        self.assertEqual(self.roaster.state, "estop")
        self.assertEqual(self.outputs.fan_percent, 0)
        self.assertFalse(self.outputs.heater_on)
        self.sensors.values[0] = 21.5
        self.advance(1)
        self.assertEqual(self.roaster.state, "estop")
        self.roaster.command("reset")
        self.assertEqual(self.roaster.state, "cooling")
        self.assertEqual(self.outputs.fan_percent, 100)

    def test_loop_stall_is_not_given_sensor_grace(self):
        self.start()
        self.now += 4
        self.roaster.tick()
        self.assertEqual(self.roaster.state, "fault")
        self.assertIn("Control update overdue", self.roaster.message)
        self.assertFalse(self.outputs.heater_on)

    def test_raw_overtemperature_bypasses_filter_and_grace(self):
        for index, temperature in ((0, 301), (1, 261), (0, 600)):
            self.setUp()
            self.start()
            self.sensors.values = [None, None]
            self.sensors.values[index] = temperature
            self.advance(1)
            self.assertEqual(self.roaster.state, "fault")
            self.assertIn("Temperature limit", self.roaster.message)
            self.assertFalse(self.outputs.heater_on)

    def test_pid_does_not_integrate_missing_time_or_kick_on_recovery(self):
        self.cfg.update(kp=0.1, ki=0.1, kd=10)
        self.sensors.values = [140, 140]
        self.start()
        before = self.roaster.pid.integral
        self.sensors.values[0] = None
        self.advance(3)
        self.assertEqual(self.roaster.pid.integral, before)
        self.sensors.values[0] = 142
        self.advance(1)
        error = self.roaster.target - self.roaster.inlet
        expected_integral = before + self.cfg["ki"] * error
        self.assertAlmostEqual(self.roaster.pid.integral, expected_integral)
        self.assertAlmostEqual(self.roaster.duty, self.cfg["kp"] * error + expected_integral)

    def test_profile_clock_continues_during_dropout(self):
        self.start()
        before = self.roaster.elapsed
        self.sensors.values[0] = None
        self.advance(3)
        self.assertAlmostEqual(self.roaster.elapsed, before + 3)

    def test_maximum_roast_time_still_applies_during_dropout(self):
        self.cfg["max_roast_s"] = 2
        self.start()
        self.sensors.values[0] = None
        self.advance(1)
        self.assertEqual(self.roaster.state, "cooling")
        self.assertFalse(self.outputs.heater_on)
        self.assertEqual(self.outputs.fan_percent, 100)

    def test_valid_hot_probe_resets_cooling_during_other_probe_dropout(self):
        self.roaster._poll(0)
        self.roaster._cool(0, "Cooling")
        self.advance(6)
        self.assertGreater(self.roaster.cool_held_s, 0)
        self.sensors.values = [None, 40]
        self.advance(1)
        self.assertEqual(self.roaster.cool_held_s, 0)

    def test_missing_or_malformed_probe_payload_uses_recovery_window(self):
        self.start()
        self.sensors.poll = lambda: setattr(self.sensors, "sample", {"thermocouples": None})
        self.advance(1)
        self.assertTrue(self.roaster.sensor_waiting)
        self.assertEqual(self.roaster.state, "roasting")
        self.assertTrue(self.outputs.heater_on)

    def test_exhaust_only_dropout_keeps_pid_using_inlet(self):
        self.cfg.update(kp=0.1, ki=0.1, kd=0)
        self.sensors.values = [140, 140]
        self.start()
        before = self.roaster.pid.integral
        self.sensors.values[1] = None
        self.advance(2)
        self.assertGreater(self.roaster.pid.integral, before)
        self.assertEqual(self.roaster.state, "roasting")
        self.assertIn("PID on inlet", self.roaster.message)

    def test_inlet_timing_stays_current_while_exhaust_is_missing(self):
        self.cfg["preflow_s"] = 0.1
        self.roaster._poll(self.now)
        self.roaster.command("start")
        self.assertEqual(self.roaster.read_dt, 0.001)
        self.sensors.values[1] = None
        self.advance(1)
        self.assertEqual(self.roaster.read_dt, 1)
        self.advance(1)
        self.assertEqual(self.roaster.read_dt, 1)

    def test_stop_during_dropout_still_cuts_heat_and_cools(self):
        self.start()
        self.sensors.values[0] = None
        self.advance(1)
        self.assertTrue(self.outputs.heater_on)
        self.roaster.command("stop")
        self.assertFalse(self.outputs.heater_on)
        self.assertEqual(self.outputs.fan_percent, 100)
        self.advance(1)
        self.assertEqual(self.roaster.state, "cooling")
        self.assertFalse(self.outputs.heater_on)

    def test_normal_profile_end_applies_during_dropout(self):
        self.roaster.profile["points"][-1]["time_s"] = 6
        self.start()
        self.advance(3)
        self.sensors.values[0] = None
        self.advance(2)
        self.assertEqual(self.roaster.state, "cooling")
        self.assertFalse(self.outputs.heater_on)
        self.assertEqual(self.outputs.fan_percent, 100)

    def test_profile_fan_changes_during_inlet_dropout(self):
        self.roaster.profile["points"].insert(1, {"time_s": 3, "inlet_c": 170, "fan_percent": 65})
        self.start()
        self.sensors.values[0] = None
        self.advance(2)
        self.assertEqual(self.roaster.stage, 1)
        self.assertEqual(self.outputs.fan_percent, 65)

    def test_exhaust_timeout_cannot_be_extended_by_valid_inlet(self):
        self.start()
        self.sensors.values[1] = None
        self.advance(5)
        self.assertEqual(self.roaster.state, "roasting")
        self.advance(0.1)
        self.assertEqual(self.roaster.state, "fault")
        self.assertFalse(self.outputs.heater_on)

    def test_ambient_fan_only_test_completes_at_60_seconds(self):
        self.start()
        self.roaster.command("stop")
        self.advance(59.9)
        self.assertEqual(self.roaster.state, "cooling")
        self.advance(0.1)
        self.assertEqual(self.roaster.state, "complete")
        self.assertEqual(self.outputs.fan_percent, 0)

    def test_profile_selection_after_complete_returns_idle_without_starting(self):
        self.start()
        self.roaster.command("first_crack")
        self.roaster.command("stop")
        self.advance(60)
        self.assertEqual(self.roaster.state, "complete")
        profile = dict(self.roaster.profile, name="Next roast")
        self.roaster.select_profile("next", profile)
        self.advance(1)
        status = self.roaster.status()
        self.assertEqual(status["state"], "idle")
        self.assertEqual(status["profile_id"], "next")
        self.assertEqual(status["profile_name"], "Next roast")
        self.assertEqual(status["elapsed_s"], 0)
        self.assertEqual(status["first_crack_s"], [])
        self.assertIsNone(self.roaster.session)
        self.assertFalse(status["heater_on"])
        self.assertEqual(status["fan_percent"], 0)
        self.roaster.command("start")
        self.assertEqual(self.roaster.state, "roasting")

    def test_invalid_or_blocked_selection_does_not_clear_state(self):
        profile = self.roaster.profile
        self.roaster.state = "complete"
        with self.assertRaises(ValueError):
            self.roaster.select_profile("bad", dict(profile, points=[]))
        self.assertEqual(self.roaster.state, "complete")
        for state in ("roasting", "cooling", "fault", "estop"):
            self.roaster.state = state
            with self.assertRaises(ValueError):
                self.roaster.select_profile("new", profile)
            self.assertEqual(self.roaster.state, state)
            self.assertEqual(self.roaster.profile_id, "test")

    def test_web_profile_selection_clears_complete_state(self):
        web = runpy.run_path(str(ROOT/"web-server/web-app.py"))["app"]
        web.config["CUPSTONE_ROASTER"] = self.roaster
        self.start()
        self.roaster.command("stop")
        self.advance(60)
        with web.test_client() as client:
            response = client.post("/api/roast", json={"action": "select", "profile_id": "preset-city-40g"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["state"], "idle")
            self.assertEqual(response.get_json()["profile_id"], "preset-city-40g")

    def test_cooling_does_not_require_matching_probes(self):
        self.sensors.values = [20, 35]
        self.start()
        self.roaster.command("stop")
        self.advance(60)
        self.assertEqual(self.roaster.state, "complete")

    def test_hot_equal_temperatures_do_not_complete(self):
        self.sensors.values = [100, 100]
        self.start()
        self.roaster.command("stop")
        self.advance(90)
        self.assertEqual(self.roaster.state, "cooling")
        self.assertEqual(self.outputs.fan_percent, 100)

    def test_cooling_dropouts_pause_hold_without_counting_missing_time(self):
        self.cfg["cool_min_s"] = 1
        self.roaster._poll(self.now)
        self.roaster._cool(self.now, "Cooling")
        self.advance(6)
        self.assertEqual(self.roaster.cool_held_s, 5)
        self.sensors.values[0] = None
        self.advance(2)
        self.assertEqual(self.roaster.cool_held_s, 5)
        self.sensors.values[0] = 21.5
        self.advance(1)
        self.assertEqual(self.roaster.cool_held_s, 5)
        self.advance(4)
        self.assertEqual(self.roaster.state, "cooling")
        self.advance(1)
        self.assertEqual(self.roaster.state, "complete")

    def test_raw_warm_reading_resets_cooling_even_when_filtered_is_cool(self):
        self.cfg["cool_min_s"] = 1
        self.roaster._poll(self.now)
        self.roaster._cool(self.now, "Cooling")
        self.advance(6)
        self.sensors.values[0] = 38
        self.advance(1)
        self.assertLess(self.roaster.inlet, 37)
        self.assertEqual(self.roaster.cool_held_s, 0)
        self.assertEqual(self.roaster.state, "cooling")

    def test_missing_probe_prevents_cooling_complete(self):
        self.start()
        self.roaster.command("stop")
        self.advance(59)
        self.sensors.values[1] = None
        self.advance(2)
        self.assertEqual(self.roaster.state, "cooling")
        self.sensors.values[1] = 21.5
        self.advance(1)
        self.assertEqual(self.roaster.state, "complete")

    def test_filters_are_independent_and_initialize_at_measurement(self):
        self.sensors.values = [21.5, 100]
        self.roaster._poll(self.now)
        self.assertEqual((self.roaster.inlet, self.roaster.exhaust), (21.5, 100))
        self.sensors.values[0] = 30
        self.now = 1
        self.roaster._poll(self.now)
        self.assertGreater(self.roaster.inlet, 21.5)
        self.assertLess(self.roaster.inlet, 30)
        self.assertEqual(self.roaster.exhaust, 100)

    def test_filter_reduces_noise_and_process_variance_controls_response(self):
        temperature_filter = TemperatureFilter()
        raw = [100 + (-2 if i % 2 else 2) for i in range(50)]
        filtered = [temperature_filter.update(value, 1, 1, 1) for value in raw]
        self.assertLess(statistics.pvariance(filtered[10:]), statistics.pvariance(raw[10:]))
        slow, fast = TemperatureFilter(), TemperatureFilter()
        for f in (slow, fast): f.update(20, 1, 1, 1)
        self.assertGreater(fast.update(30, 1, 10, 1), slow.update(30, 1, 0.1, 1))

    def test_long_idle_gap_resets_filter(self):
        self.roaster._poll(0)
        self.sensors.values = [100, 110]
        self.roaster._poll(10)
        self.assertEqual((self.roaster.inlet, self.roaster.exhaust), (100, 110))

    def test_csv_records_raw_and_filtered_and_keeps_errors(self):
        self.roaster._poll(0)
        self.sensors.values[0] = 30
        self.roaster._poll(1)
        output = StringIO()
        session = {"writer": csv.writer(output), "started_ms": 0, "rows": 0, "file": output}
        recorder = CsvRecorder(lambda: {}, lambda: ROOT)
        recorder._write_sample(session, self.roaster.sample(), 1000)
        rows = list(csv.reader(StringIO(output.getvalue())))
        self.assertTrue(all(len(row) == len(COLUMNS) for row in rows))
        self.assertEqual(float(rows[0][COLUMNS.index("raw_temperature_c")]), 30)
        self.assertLess(float(rows[0][COLUMNS.index("temperature_c")]), 30)
        self.sensors.values[0] = None
        self.roaster._poll(2)
        output.seek(0); output.truncate()
        recorder._write_sample(session, self.roaster.sample(), 2000)
        row = next(csv.reader(StringIO(output.getvalue())))
        self.assertEqual(row[COLUMNS.index("temperature_c")], "")
        self.assertEqual(row[COLUMNS.index("raw_temperature_c")], "")
        self.assertTrue(row[COLUMNS.index("error")])

    def test_legacy_settings_load_without_losing_custom_values(self):
        legacy = dict(self.cfg, cool_below_c=40, cool_hold_s=30, cool_difference_c=5)
        for key in SENSOR_DEFAULTS: legacy.pop(key)
        normalized = validate_settings(legacy)
        self.assertEqual(set(normalized), set(FIELDS))
        self.assertEqual(normalized["cool_below_c"], 40)
        self.assertEqual(normalized["cool_hold_s"], 30)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"settings.json"
            path.write_text(json.dumps(legacy))
            self.roaster.settings_path = path
            info = self.roaster.settings_status()
            self.assertEqual(info["saved"]["sensor_grace_s"], 5)
            self.roaster.save_settings(normalized, info["revision"])
            self.assertEqual(set(read_document(path)[0]), set(FIELDS))

    def test_short_relay_windows_are_allowed(self):
        for window in (4, 10, 15, 29.5):
            with self.subTest(window=window):
                settings = validate_settings(dict(self.cfg, relay_window_s=window))
                self.assertEqual(settings["relay_window_s"], window)

    def test_invalid_relay_timing_is_rejected(self):
        cases = [
            {"relay_window_s": 0}, {"relay_window_s": -1},
            {"relay_window_s": float("nan")}, {"relay_window_s": float("inf")},
            {"relay_window_s": True}, {"relay_window_s": 3.9},
            {"relay_window_s": 10, "relay_min_pulse_s": 1},
            {"relay_window_s": 10, "relay_min_pulse_s": 5.1},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    validate_settings(dict(self.cfg, **changes))

    def test_short_relay_window_preserves_pulses_off_gaps_and_stop(self):
        self.cfg.update(relay_window_s=10, heater_max_percent=40)
        self.start()
        self.assertTrue(self.outputs.heater_on)
        self.assertEqual(self.roaster.pulse, 4)
        self.advance(2.9)
        self.assertTrue(self.outputs.heater_on)
        self.advance(0.1)
        self.assertFalse(self.outputs.heater_on)
        self.advance(5.9)
        self.assertFalse(self.outputs.heater_on)
        self.advance(0.1)
        self.assertTrue(self.outputs.heater_on)
        self.assertEqual(self.roaster.window, 1)
        self.roaster.command("stop")
        self.assertFalse(self.outputs.heater_on)
        self.assertEqual(self.outputs.fan_percent, 100)

    def test_web_debug_can_save_a_short_relay_window(self):
        class Inputs(HTMLParser):
            def __init__(self):
                super().__init__()
                self.window = None

            def handle_starttag(self, tag, attributes):
                attributes = dict(attributes)
                if tag == "input" and attributes.get("name") == "relay_window_s":
                    self.window = attributes

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"settings.json"
            path.write_text(json.dumps(self.cfg))
            self.roaster.settings_path = path
            web = runpy.run_path(str(ROOT/"web-server/web-app.py"))["app"]
            web.config["CUPSTONE_ROASTER"] = self.roaster
            with web.test_client() as client:
                form = Inputs()
                form.feed(client.get("/debug").get_data(as_text=True))
                self.assertIsNotNone(form.window)
                self.assertNotIn("min", form.window)
                info = client.get("/api/roaster-settings").get_json()
                settings = dict(info["saved"], relay_window_s=10)
                response = client.post("/api/roaster-settings", json={
                    "settings": settings, "revision": info["revision"]})
                self.assertEqual(response.status_code, 200)
                saved = response.get_json()
                self.assertEqual(saved["active"]["relay_window_s"], 10)
                self.assertEqual(saved["restart_pending"], [])
                self.assertEqual(read_document(path)[0]["relay_window_s"], 10)
                self.assertFalse(self.outputs.heater_on)
                self.assertEqual(self.outputs.fan_percent, 0)
                response = client.post("/api/roaster-settings", json={
                    "settings": dict(settings, relay_window_s=0),
                    "revision": saved["revision"]})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(read_document(path)[0]["relay_window_s"], 10)

    def test_bad_filter_and_grace_settings_rejected(self):
        for key, values in (("kalman_process_variance", [0, -1, float("nan")]),
                            ("kalman_measurement_variance", [0, float("inf")]),
                            ("sensor_grace_s", [1, 11])):
            for value in values:
                bad = dict(self.cfg); bad[key] = value
                with self.assertRaises(ValueError): validate_settings(bad)

    def test_web_start_reports_roasting_after_first_control_tick(self):
        web = runpy.run_path(str(ROOT/"web-server/web-app.py"))["app"]
        web.config["CUPSTONE_ROASTER"] = self.roaster
        with web.test_client() as client:
            response = client.post("/api/roast", json={"action": "start"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["state"], "roasting")
            self.advance(0.1)
            status = client.get("/api/roast").get_json()
            self.assertEqual(status["state"], "roasting")
            self.assertEqual(status["fan_percent"], 55)
            self.assertFalse(status["heater_on"])

    def test_web_api_publishes_raw_filtered_and_waiting(self):
        web = runpy.run_path(str(ROOT/"web-server/web-app.py"))["app"]
        web.config["CUPSTONE_ROASTER"] = self.roaster
        web.config["CUPSTONE_SENSOR_SOURCE"] = self.roaster.sample
        self.start()
        self.sensors.values[0] = 30
        self.advance(1)
        with web.test_client() as client:
            sample = client.get("/api/sensors").get_json()
            self.assertEqual(sample["thermocouples"][0]["raw_temperature_c"], 30)
            self.assertLess(sample["thermocouples"][0]["temperature_c"], 30)
            self.sensors.values[0] = None
            self.advance(1)
            status = client.get("/api/roast").get_json()
            self.assertTrue(status["sensor_waiting"])
            self.assertTrue(status["heater_on"])


if __name__ == "__main__":
    unittest.main()
