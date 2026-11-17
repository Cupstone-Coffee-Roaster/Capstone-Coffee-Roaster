# Check Wi-Fi and offer a local setup page when the QR button requests it.

import configparser
import json
import grp
from os import chmod, chown, getenv, umask
from pathlib import Path
from queue import Queue
import secrets
import socket
import subprocess
from threading import Lock, Thread
from time import sleep
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, session
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
INTERFACE = getenv("CUPSTONE_WIFI_INTERFACE", "wlan0")
STATUS_PATH = Path("/run/cupstone-wifi/status.json")
STATE_DIR = Path("/var/lib/cupstone-wifi")
PROFILE_DIR = Path("/etc/NetworkManager/system-connections")
HOTSPOT_ID = "92591845-c7ef-4853-a031-a4dd94b42fd1"
SETUP_IP = "10.42.0.1"


def nmcli(*args, wait=15):
    # Capture command output so credentials never appear in the service log.
    result = subprocess.run(
        ["nmcli", "--wait", str(wait), *args],
        capture_output=True, text=True, timeout=wait + 5,
    )
    if result.returncode:
        raise RuntimeError(f"NetworkManager {args[0]} failed with exit code {result.returncode}")
    return result.stdout.strip()


def connected():
    # A hotspot also reports connected, so check which connection is active.
    state = nmcli("-g", "GENERAL.STATE", "device", "show", INTERFACE)
    connection = nmcli("-g", "GENERAL.CON-UUID", "device", "show", INTERFACE)
    return state.startswith("100") and connection not in ("", "--", HOTSPOT_ID)


def keyfile_value(value):
    # Escape values using NetworkManager's keyfile format.
    return value.replace("\\", "\\\\").replace(" ", "\\s").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def save_connection(connection_id, name, ssid, password, hotspot=False):
    profile = configparser.ConfigParser(interpolation=None)
    profile["connection"] = {
        "id": name, "uuid": connection_id, "type": "wifi",
        "interface-name": INTERFACE, "autoconnect": "false" if hotspot else "true",
    }
    profile["wifi"] = {
        "ssid": keyfile_value(ssid),
        "mode": "ap" if hotspot else "infrastructure",
    }
    if hotspot:
        profile["wifi"].update({"band": "bg", "channel": "6"})
    else:
        profile["wifi"]["hidden"] = "true"
    if password:
        profile["wifi-security"] = {"key-mgmt": "wpa-psk", "psk": keyfile_value(password)}
    profile["ipv4"] = {"method": "shared" if hotspot else "auto"}
    profile["ipv6"] = {"method": "disabled" if hotspot else "auto"}
    if hotspot:
        profile["ipv4"]["address1"] = SETUP_IP + "/24"

    # Write the secret to a root-only file instead of passing it as an argument.
    path = PROFILE_DIR / f"cupstone-{connection_id}.nmconnection"
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        chmod(temporary, 0o600)
        profile.write(output, space_around_delimiters=False)
    temporary.replace(path)
    try:
        nmcli("connection", "load", str(path))
    except (RuntimeError, subprocess.TimeoutExpired, OSError):
        path.unlink(missing_ok=True)
        raise
    return path


class WifiSetup:
    def __init__(self):
        STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
        password_path = STATE_DIR / "hotspot-password"
        if not password_path.exists():
            with password_path.open("x") as output:
                chmod(password_path, 0o600)
                output.write(secrets.token_hex(5))
        self.password = password_path.read_text().strip()
        self.ssid = "Cupstone-Setup-" + Path("/etc/machine-id").read_text().strip()[-4:]
        self.jobs = Queue(maxsize=1)
        self.connection_lock = Lock()
        self.status = {}

    def publish(self, mode, message=""):
        self.status = {
            "mode": mode, "ssid": self.ssid, "password": self.password,
            "url": "http://" + SETUP_IP, "message": message,
        }
        temporary = STATUS_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.status) + "\n")
        chmod(temporary, 0o644)
        temporary.replace(STATUS_PATH)

    def start_hotspot(self, message=""):
        nmcli("connection", "up", "uuid", HOTSPOT_ID, wait=30)
        self.publish("setup", message)

    def connect(self, ssid, password):
        self.publish("connecting", "Connecting to your Wi-Fi")
        connection_id = str(uuid4())
        path = None
        try:
            path = save_connection(connection_id, "Cupstone Wi-Fi", ssid, password)
            # The Pi's radio switches from the setup network to the chosen network.
            nmcli("connection", "up", "uuid", connection_id, wait=35)
            if not connected():
                raise RuntimeError("Wi-Fi did not connect")
        except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
            print(f"Wi-Fi connection attempt failed: {error}", flush=True)
            # Remove only this attempt and keep all older saved networks.
            try:
                nmcli("connection", "delete", "uuid", connection_id)
            except (RuntimeError, subprocess.TimeoutExpired, OSError):
                pass
            if path:
                path.unlink(missing_ok=True)
            self.start_hotspot("Could not connect. Check the network name and password, then try again.")
            return False
        self.publish("connected")
        return True

    def web_app(self):
        app = Flask(__name__, template_folder=str(ROOT / "web-server/templates"),
                    static_folder=str(ROOT / "web-server/static"))
        app.secret_key = secrets.token_hex(32)
        app.config["MAX_CONTENT_LENGTH"] = 4096

        @app.after_request
        def no_cache(response):
            response.headers["Cache-Control"] = "no-store"
            return response

        @app.route("/", methods=["GET", "POST"])
        def setup():
            error = None
            if "csrf" not in session:
                session["csrf"] = secrets.token_urlsafe(24)
            if request.method == "POST":
                if not secrets.compare_digest(request.form.get("csrf", ""), session["csrf"]):
                    abort(403)
                ssid = request.form.get("ssid", "")
                password = request.form.get("password", "")
                if not 1 <= len(ssid.encode("utf-8")) <= 32 or any(c in ssid for c in "\x00\n\r"):
                    error = "Enter a network name between 1 and 32 bytes."
                elif password and not (
                    8 <= len(password) <= 63 and all(32 <= ord(c) <= 126 for c in password)
                    or len(password) == 64 and all(c in "0123456789abcdefABCDEF" for c in password)
                ):
                    error = "Use an 8 to 63 character Wi-Fi password or a 64 digit hexadecimal key."
                elif not self.connection_lock.acquire(blocking=False):
                    error = "A connection attempt is already in progress."
                else:
                    self.jobs.put_nowait((ssid, password))
                    return redirect("/connecting", code=303)
            return render_template("wifi_setup.html", status=self.status, error=error,
                                   connecting=False), 400 if error else 200

        @app.get("/connecting")
        def connecting_page():
            return render_template("wifi_setup.html", status=self.status, connecting=True)

        return app

    def run(self):
        self.publish("checking", "Checking Wi-Fi")
        if connected():
            self.publish("connected")
            return

        self.publish("starting", "Wi-Fi is needed to open the dashboard. Starting setup.")
        save_connection(HOTSPOT_ID, "Cupstone Setup", self.ssid, self.password, hotspot=True)
        self.start_hotspot()
        server = make_server(SETUP_IP, 80, self.web_app(), threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            while True:
                ssid, password = self.jobs.get()
                # Allow the browser to receive the confirmation before Wi-Fi switches.
                sleep(3)
                try:
                    if self.connect(ssid, password):
                        return
                finally:
                    self.connection_lock.release()
                    self.jobs.task_done()
        finally:
            server.shutdown()
            thread.join()
            server.server_close()


def main():
    umask(0o077)
    setup = WifiSetup()
    control_path = STATUS_PATH.parent / "control.sock"
    control_path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:
        control.bind(str(control_path))
        chown(control_path, 0, grp.getgrnam(getenv("CUPSTONE_WIFI_GROUP", "cupstone")).gr_gid)
        chmod(control_path, 0o660)
        setup.publish("idle")
        while True:
            # The display asks for a check only when the QR button is selected.
            if control.recv(32) != b"setup":
                continue
            try:
                setup.run()
            except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
                setup.publish("error", "Wi-Fi setup could not start. Check the service log.")
                print(f"Wi-Fi setup failed: {error}", flush=True)


if __name__ == "__main__":
    main()
