# Start the on-device menu and web dashboard.

from argparse import ArgumentParser
from contextlib import contextmanager, nullcontext
from os import getenv
from pathlib import Path
from queue import Empty, Queue
from signal import SIGTERM, signal
import json
import runpy
import socket
import subprocess
import sys
from textwrap import wrap
from threading import Thread
from time import monotonic, sleep

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

# Make the shared profile module available when this file runs directly.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from profile_builder import ProfileBuilder
from screens import draw_profile_builder
from roast_profiles import profile_catalog, read_profile
from roaster import Roaster, Outputs, load_settings


WIDTH, HEIGHT = 240, 320
ROTATION = 180
SPI_HZ = 20_000_000
USE_BGR = False
# Backlight control uses BCM GPIO18, physical pin 12.
BACKLIGHT_PIN = 18
BACKLIGHT_ACTIVE_HIGH = True
STATIC_DIR = ROOT / "web-server" / "static"
LOGO_PATH = STATIC_DIR / "img" / "cupstone-logo.png"
MENU_ITEMS = ("Select Roast Profile", "Build a Profile", "Begin Roasting", "Toggle Sensors")
SENSOR_SELECTION = MENU_ITEMS.index("Toggle Sensors")
PAIRING_SELECTION = len(MENU_ITEMS)
POWER_SELECTION = PAIRING_SELECTION + 1
QR_PATH = Path(__file__).resolve().parent / "assets" / "cupstone-qr.png"
WIFI_QR_PATH = QR_PATH.with_name("wifi-setup-qr.png")
WIFI_STATUS_PATH = Path("/run/cupstone-wifi/status.json")


@contextmanager
def run_web_dashboard(sensors, simulator=None, roaster=None):
    try:
        # Load the web app and give it access to the latest sensor readings.
        from werkzeug.serving import make_server
        web = runpy.run_path(str(ROOT / "web-server" / "web-app.py"))["app"]
        web.config["CUPSTONE_SENSOR_SOURCE"] = roaster.sample if roaster else lambda: sensors.sample
        web.config["CUPSTONE_ROASTER"] = roaster
        bind_address = "0.0.0.0"
        if simulator:
            bind_address = "127.0.0.1"
            web.config["CUPSTONE_DATA_DIR"] = simulator.data_dir
        if simulator is None and getenv("CUPSTONE_HTTPS_PROXY") == "1":
            from werkzeug.middleware.proxy_fix import ProxyFix

            # Only accept the proxy's HTTPS scheme when the backend is local.
            web.wsgi_app = ProxyFix(web.wsgi_app, x_proto=1)
            bind_address = "127.0.0.1"
        server = make_server(bind_address, 5000, web, threaded=True)
    except ImportError as error:
        print(f"Web dashboard unavailable: {error}. Install Flask in the app's Python environment.", flush=True)
        yield
        return
    except (OSError, SystemExit) as error:
        print(f"Web dashboard could not start on port 5000: {error}", flush=True)
        yield
        return

    # Serve web requests alongside the display menu.
    thread = Thread(target=server.serve_forever, name="Cupstone web dashboard", daemon=True)
    thread.start()
    if simulator:
        print("Simulator dashboard at http://localhost:5000", flush=True)
    try:
        yield
    finally:
        # Stop the dashboard when the menu exits.
        server.shutdown()
        thread.join()
        server.server_close()
        web.extensions["csv_recorder"].stop()


def make_display():
    import board
    import digitalio
    from adafruit_rgb_display.st7789 import ST7789

    display = ST7789(
        board.SPI(),
        cs=None,  # Linux drives CE0
        dc=digitalio.DigitalInOut(board.D25),
        rst=digitalio.DigitalInOut(board.D24),
        width=WIDTH,
        height=HEIGHT,
        baudrate=SPI_HZ,
    )
    display.write(0x20)  # Disable display inversion for this panel
    if USE_BGR:
        display.write(0x36, b"\xC8")
    return display


def watch_encoder(a, b, events):
    previous = (a.value, b.value)
    last_detent = previous if previous[0] == previous[1] else None

    def read_knob():
        nonlocal previous, last_detent
        current = (a.value, b.value)
        prior = previous
        previous = current

        # Both matching states are detents. Ignore repeated readings.
        if current[0] != current[1] or current == last_detent:
            return
        # The channel that changed on the last edge tells us the direction.
        if last_detent is not None and prior[0] != prior[1]:
            events.put("next" if prior[0] == current[0] else "previous")
        last_detent = current

    for channel in (a, b):
        channel.when_activated = read_knob
        channel.when_deactivated = read_knob

def load_fonts():
    fonts_dir = STATIC_DIR / "fonts"

    try:
        heading = ImageFont.truetype(
            str(fonts_dir / "LeagueSpartan-VariableFont_wght.ttf"), 24
        )
        body = ImageFont.truetype(
            str(fonts_dir / "Nunito-VariableFont_wght.ttf"), 16
        )
        heading.set_variation_by_axes([700])  # Bold
        body.set_variation_by_axes([500])     # Regular

        for font in (heading, body):
            print(f"Loaded {font.getname()} from {font.path}", flush=True)
        return heading, body
    except OSError as error:
        # Use the default font if the bundled fonts fail to load.
        print(f"Font load failed in {fonts_dir}: {error}", flush=True)
        font = ImageFont.load_default()
        return font, font


def draw_header(frame, draw, heading, selected):
    # Draw the bean at a larger size for smoother edges.
    bean = Image.new("RGBA", (128, 128))
    icon = ImageDraw.Draw(bean)
    icon.ellipse((27, 14, 100, 113), fill="#824527")
    icon.arc((27, 14, 100, 113), 288, 72, fill="#532b18", width=10)
    icon.arc((59, 30, 82, 97), 90, 270, fill="#532b18", width=8)
    bean = bean.rotate(-37, resample=Image.Resampling.BICUBIC)
    bean = bean.resize((32, 32), Image.Resampling.LANCZOS)
    frame.paste(bean, (12, 17), bean)
    draw.text((50, 22), "Cupstone", font=heading, fill="#201a16")

    # Use a small QR icon for the phone connection screen.
    pairing_selected = selected == PAIRING_SELECTION
    draw.rounded_rectangle(
        (154, 14, 186, 50), radius=9,
        fill="#824527" if pairing_selected else "#eae1d6",
    )
    ink = "#fffdf9" if pairing_selected else "#201a16"
    for x, y in ((160, 22), (172, 22), (160, 34)):
        draw.rectangle((x, y, x + 7, y + 7), outline=ink, width=2)
    draw.rectangle((172, 34, 175, 37), fill=ink)
    draw.rectangle((177, 39, 180, 42), fill=ink)

    power_selected = selected == POWER_SELECTION
    draw.rounded_rectangle(
        (192, 14, 228, 50), radius=9, fill="#824527" if power_selected else "#eae1d6"
    )
    # Keep the power icon legible against either button color.
    ink = "#fffdf9" if power_selected else "#201a16"
    draw.arc((202, 24, 218, 41), 305, 595, fill=ink, width=2)
    draw.line((210, 21, 210, 32), fill=ink, width=2)


def read_wifi_status():
    try:
        status = json.loads(WIFI_STATUS_PATH.read_text())
        return status if isinstance(status, dict) else {}
    except (OSError, ValueError):
        return {}


def request_wifi_setup():
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:
            control.settimeout(1)
            control.connect(str(WIFI_STATUS_PATH.parent / "control.sock"))
            control.send(b"setup")
    except OSError:
        return {"mode": "error", "message": "Wi-Fi setup service unavailable"}
    return {"mode": "checking"}


def draw_screen(page, selected, fonts, confirm_power=False, sensors_enabled=False, wifi_status=None):
    frame = Image.new("RGB", (WIDTH, HEIGHT), "#fffdf9")
    draw = ImageDraw.Draw(frame)
    heading, body = fonts

    if page in ("Menu", "Confirm shutdown"):
        draw_header(frame, draw, heading, selected)
        for index, label in enumerate(MENU_ITEMS):
            top = 86 + 56 * index
            active = index == selected
            draw.rounded_rectangle(
                (12, top, WIDTH - 13, top + 44),
                radius=12,
                fill="#824527" if active else "#eae1d6",
            )
            draw.text(
                (24, top + 11), label, font=body, fill="#fffdf9" if active else "#201a16"
            )
            # Show whether live sensor readings are enabled.
            if index == SENSOR_SELECTION:
                draw.ellipse(
                    (202, top + 14, 218, top + 30),
                    fill="#258453" if sensors_enabled else "#bc3f48",
                    outline="#fffdf9",
                )
        if page == "Confirm shutdown":
            # Dim the menu behind the shutdown dialog.
            frame = Image.blend(frame, Image.new("RGB", frame.size, "#201a16"), 0.4)
            draw = ImageDraw.Draw(frame)
            draw.rounded_rectangle((14, 100, 225, 220), radius=12, fill="#fffdf9")
            draw.text((120, 130), "Shut down?", font=heading, fill="#201a16", anchor="mm")
            for x, label, active in (
                (27, "Cancel", not confirm_power),
                (123, "Shut down", confirm_power),
            ):
                draw.rounded_rectangle(
                    (x, 155, x + 89, 192), radius=8, fill="#824527" if active else "#eae1d6"
                )
                draw.text(
                    (x + 45, 174), label, font=body,
                    fill="#fffdf9" if active else "#201a16", anchor="mm",
                )
    elif page == "Wi-Fi setup":
        status = wifi_status or {}
        mode = status.get("mode", "checking")
        title = "Checking Wi-Fi" if mode == "checking" else "Wi-Fi required"
        draw.text((14, 22), title, font=heading, fill="#201a16")
        if mode in ("setup", "connecting"):
            draw.text((14, 54), "Join this Wi-Fi", font=body, fill="#695b50")
            draw.rounded_rectangle((12, 76, WIDTH - 13, 126), radius=10, fill="#eae1d6")
            draw.text((24, 82), status.get("ssid", ""), font=body, fill="#201a16")
            draw.text((24, 104), "Password " + status.get("password", ""),
                      font=body, fill="#201a16")
            try:
                with Image.open(WIFI_QR_PATH) as source:
                    qr = source.convert("RGB")
                # Keep whole QR pixels and its white border for easy scanning.
                frame.paste(qr, ((WIDTH - qr.width) // 2, 132))
            except OSError as error:
                print(f"Could not open Wi-Fi setup QR code: {error}", flush=True)
                draw.text((14, 170), "Open the link below", font=body, fill="#695b50")
            draw.text((WIDTH // 2, 261), status.get("url", "http://10.42.0.1"),
                      font=body, fill="#201a16", anchor="mm")
            message = "Connecting to your Wi-Fi" if mode == "connecting" else status.get("message", "")
            for index, line in enumerate(wrap(message, 27)[:2]):
                draw.text((14, 281 + 19 * index), line, font=body, fill="#bc3f48")
        else:
            message = status.get("message", "Checking your Wi-Fi connection")
            for index, line in enumerate(wrap(message, 26)):
                draw.text((14, 80 + 23 * index), line, font=body, fill="#695b50")
    elif page == "Connect phone":
        draw.text((16, 22), "Connect your phone", font=heading, fill="#201a16")
        try:
            with Image.open(QR_PATH) as source:
                qr = source.convert("RGB")
            # Keep the QR pixels and white border sharp for phone cameras.
            frame.paste(qr, ((WIDTH - qr.width) // 2, 66))
        except OSError as error:
            print(f"Could not open QR code: {error}", flush=True)
            draw.text((16, 110), "Open the link below", font=body, fill="#695b50")
        draw.text(
            (WIDTH // 2, 278), "cupstone.themartin.us",
            font=body, fill="#201a16", anchor="mm",
        )
    elif page in ("Show logo", "Goodbye"):
        frame.paste("white", (0, 0, WIDTH, HEIGHT))
        try:
            with Image.open(LOGO_PATH) as source:
                logo = ImageOps.contain(source.convert("RGBA"), (WIDTH - 24, HEIGHT - 56))
            position = ((WIDTH - logo.width) // 2, (HEIGHT - 36 - logo.height) // 2)
            frame.paste(logo, position, logo.getchannel("A"))
        except OSError as error:
            print(f"Could not open logo: {error}", flush=True)
            draw.text((16, 112), "Could not open logo", font=body, fill="#201a16")
            draw.text((16, 140), "Check the terminal", font=body, fill="#695b50")
        if page == "Goodbye":
            draw.text((WIDTH // 2, 225), "Goodbye!", font=heading, fill="#201a16", anchor="mm")
    elif page == "Shutdown failed":
        draw.text((16, 32), "Shutdown failed", font=heading, fill="#201a16")
        draw.text((16, 76), "Check the terminal.", font=body, fill="#695b50")
    else:
        # Use the panel test pattern for pages without a screen yet.
        for index, color in enumerate(("red", "green", "blue")):
            top = 16 + 86 * index
            draw.rectangle((12, top, WIDTH - 13, top + 72), fill=color)

    if page not in ("Menu", "Confirm shutdown", "Goodbye"):
        ink = "#201a16" if page in ("Show logo", "Shutdown failed") else "white"
    return frame

def update_display(display, frame, previous=None):
    # Find the changed region in the panel's coordinates after rotation.
    frame = frame.rotate(ROTATION, expand=True)
    if previous is None:
        display.image(frame)
    else:
        # Send only the part of the frame that changed over SPI.
        bounds = ImageChops.difference(previous, frame).getbbox()
        if bounds is not None:
            left, top, _, _ = bounds
            display.image(frame.crop(bounds), x=left, y=top)
    return frame



def main(simulate=False, scale=2):
    if simulate:
        sys.path.insert(0, str(ROOT / ".simulator"))
        try:
            from simulator import Simulator
        except ImportError as error:
            raise SystemExit(
                "Install the local simulator dependencies with "
                "python -m pip install -r .simulator/requirements.txt"
            ) from error
        with Simulator(ROOT, scale) as desktop:
            settings_path = desktop.data_dir / "roaster_settings.json"
            settings_path.parent.mkdir(parents=True, exist_ok=True)
            if not settings_path.exists():
                settings_path.write_text(json.dumps(load_settings(), indent=2) + "\n")
            settings = load_settings(settings_path)
            with Roaster(desktop.sensors, settings, Outputs(settings, simulate=True),
                         log_dir=desktop.data_dir / "roasts", settings_path=settings_path) as roaster:
                with run_web_dashboard(desktop.sensors, desktop, roaster):
                    run_menu(desktop.sensors, desktop, roaster)
        return

    import board
    from live_sensors import LiveThermocouples

    settings = load_settings()
    probes = (("Inlet", board.D5), ("Exhaust", getattr(board, f"D{settings['outlet_cs_pin']}")))
    with LiveThermocouples(probes) as sensors:
        with Roaster(sensors, settings, Outputs(settings), log_dir=ROOT / "data" / "roasts") as roaster:
            with run_web_dashboard(sensors, roaster=roaster):
                run_menu(sensors, roaster=roaster)


@contextmanager
def open_backlight():
    from gpiozero import DigitalOutputDevice

    with DigitalOutputDevice(
        BACKLIGHT_PIN, active_high=BACKLIGHT_ACTIVE_HIGH, initial_value=False,
    ) as backlight:
        try:
            yield backlight
        finally:
            # Darken the display when the app exits or its service stops.
            backlight.off()


@contextmanager
def open_controls(events):
    from gpiozero import Button, DigitalInputDevice

    with (
        DigitalInputDevice(17, pull_up=True) as a,
        DigitalInputDevice(27, pull_up=True) as b,
        Button(22, pull_up=True, bounce_time=0.03) as select,
        Button(3, pull_up=True, bounce_time=0.03) as back,
    ):
        watch_encoder(a, b, events)
        select.when_pressed = lambda: events.put("select")
        back.when_pressed = lambda: events.put("back_pressed")
        back.when_released = lambda: events.put("back")
        yield


def launch_doom(display, events, roaster, simulator=None):
    if simulator:
        raise RuntimeError("DOOM needs the Pi display. Exit this message with Back.")
    directory = Path(__file__).resolve().parent / "DOOM"
    engine = directory / "doom-tft"
    wad = directory / "doom1.wad"
    if not wad.is_file():
        wad = Path("/usr/share/games/doom/freedoom1.wad")
    if not engine.is_file() or not wad.is_file():
        raise RuntimeError("Install doom-tft and doom1.wad in on-device-codebase/DOOM first.")

    # Keep web requests from starting a roast while the game owns the screen.
    with roaster.lock:
        if roaster.state != "idle":
            raise RuntimeError("Return to the idle main menu before playing DOOM.")
        roaster.outputs.set(False, 0)
        roaster.doom_active = True
    try:
        game = runpy.run_path(str(directory / "doom_tft.py"))
        display.image(Image.new("RGB", (WIDTH, HEIGHT)))
        game["play"](engine, wad, display=display, events=events,
                     should_stop=lambda: roaster.status()["state"] != "idle")
    finally:
        with roaster.lock:
            roaster.doom_active = False
        # Do not let leftover game inputs select something in the menu.
        while True:
            try:
                events.get_nowait()
            except Empty:
                break


def run_menu(sensors, simulator=None, roaster=None):
    events = simulator if simulator else Queue()
    with (roaster.lock if roaster else nullcontext()):
        display = simulator if simulator else make_display()
    if roaster and not simulator:
        display = LockedDisplay(display, roaster.lock)
    wifi_read = simulator.read_wifi_status if simulator else read_wifi_status
    wifi_request = simulator.request_wifi_setup if simulator else request_wifi_setup
    fonts = load_fonts()
    page = "Menu"
    selected = 0
    confirm_power = False
    builder = None
    wifi_status = {}
    next_wifi_check = 0.0
    roast_selected = 0
    available_profiles = []
    profile_selected = 0
    notice = ""
    back_presses = []
    back_pressed = False
    next_roast_refresh = 0.0
    last_roast_view = None

    # Desktop events and GPIO events use the same menu actions.
    with (
        (nullcontext(None) if simulator else open_backlight()) as backlight,
        (nullcontext() if simulator else open_controls(events)),
    ):
        previous = update_display(display, draw_screen(page, selected, fonts))
        if backlight is not None:
            backlight.on()
        # GPIO callbacks queue events for the menu to handle.
        while True:
            # Watch for the result only while the Wi-Fi setup screen is open.
            if page == "Wi-Fi setup" and monotonic() >= next_wifi_check:
                status = wifi_read()
                next_wifi_check = monotonic() + 1.0
                if status.get("mode") not in (None, "idle") and status != wifi_status:
                    wifi_status = status
                    if status.get("mode") == "connected":
                        page = "Connect phone"
                    previous = update_display(
                        display, draw_screen(page, selected, fonts,
                                             sensors_enabled=sensors.enabled,
                                             wifi_status=wifi_status), previous,
                    )
            roast_status = roaster.status() if roaster else {}
            if roast_status.get("state") in ("roasting", "cooling", "fault", "estop", "complete"):
                page = "Roast"
            elif page == "Roast" and roast_status.get("state") == "idle":
                page, notice, roast_selected = "Menu", "", 0
                previous = update_display(display, draw_screen(page, selected, fonts, sensors_enabled=sensors.enabled), previous)
            if page == "Roast":
                roast_selected = min(roast_selected, len(roast_actions(roast_status)) - 1)
                now = monotonic()
                view = (roast_status.get("state"), roast_selected, notice, roast_status.get("sensor_waiting"))
                # Refresh telemetry once a second; show state and control changes immediately.
                if now >= next_roast_refresh or view != last_roast_view:
                    shown = dict(roast_status)
                    if notice:
                        shown["message"] = notice
                    previous = update_display(display, draw_roast(shown, roast_selected, fonts), previous)
                    next_roast_refresh = now + 1.0
                    last_roast_view = view
            try:
                # Wait for input until the next sensor reading is due.
                timeout = 0.2
                if page == "Wi-Fi setup":
                    wifi_timeout = max(0, next_wifi_check - monotonic())
                    timeout = min(timeout, wifi_timeout) if timeout is not None else wifi_timeout
                action = events.get(timeout=timeout)
            except Empty:
                continue
            if action == "back_pressed":
                back_pressed = True
                continue
            if action == "back":
                # Ignore the release of a Back hold that ended DOOM.
                if not simulator and not back_pressed:
                    continue
                back_pressed = False
            # Only five consecutive Back presses on the main menu count.
            if page == "Menu" and action == "back":
                now = monotonic()
                back_presses = [pressed for pressed in back_presses if now - pressed <= 2]
                back_presses.append(now)
                if len(back_presses) < 5:
                    continue
                back_presses.clear()
                try:
                    launch_doom(display, events, roaster, simulator)
                except (OSError, RuntimeError) as error:
                    print(f"DOOM could not run: {error}", flush=True)
                    notice = str(error)
                    page = "Roast notice"
                if page == "Roast notice":
                    frame = draw_roast_notice(notice, fonts, heading="DOOM")
                else:
                    frame = draw_screen(page, selected, fonts, sensors_enabled=sensors.enabled)
                previous = update_display(display, frame)
                continue
            back_presses.clear()
            if page == "Roast":
                current = roaster.status()
                if current["state"] != roast_status["state"]:
                    # Redraw changed buttons before accepting a selection.
                    continue
                choices = roast_actions(current)
                roast_selected = min(roast_selected, len(choices) - 1)
                if action in ("next", "previous"):
                    roast_selected = (roast_selected + (1 if action == "next" else -1)) % len(choices)
                elif action == "select" or (action == "back" and current["state"] == "complete"):
                    command = "acknowledge" if action == "back" else choices[roast_selected][0]
                    try:
                        roaster.command(command)
                        notice = ""
                    except ValueError as error:
                        notice = str(error)
                    else:
                        if command == "acknowledge":
                            page = "Menu"
                            roast_selected = 0
                            previous = update_display(display, draw_screen(page, selected, fonts, sensors_enabled=sensors.enabled), previous)
                continue
            elif page == "Select Roast Profile":
                if action == "back":
                    page = "Menu"
                elif available_profiles and action in ("next", "previous"):
                    profile_selected = (profile_selected + (1 if action == "next" else -1)) % len(available_profiles)
                elif available_profiles and action == "select":
                    item = available_profiles[profile_selected]
                    roaster.select_profile(item["id"], read_profile(item["id"]))
                    page = "Menu"
                frame = draw_profile_selection(available_profiles, profile_selected, fonts) if page != "Menu" else draw_screen(page, selected, fonts, sensors_enabled=sensors.enabled)
                previous = update_display(display, frame, previous)
                continue
            elif page == "Menu":
                if action == "select":
                    if selected == POWER_SELECTION:
                        page = "Confirm shutdown"
                        confirm_power = False
                    elif selected == PAIRING_SELECTION:
                        wifi_status = wifi_read()
                        if wifi_status.get("mode") not in ("setup", "starting", "connecting"):
                            wifi_status = wifi_request()
                            # Let the service publish a fresh result before checking its file.
                            next_wifi_check = monotonic() + 1.0
                        page = "Wi-Fi setup"
                    elif selected == SENSOR_SELECTION:
                        # Toggle live readings without leaving the menu.
                        try:
                            roaster.toggle_sensors()
                        except ValueError as error:
                            notice = str(error)
                    else:
                        page = MENU_ITEMS[selected]
                        if page == "Select Roast Profile":
                            available_profiles = profile_catalog()
                            profile_selected = 0
                        elif page == "Begin Roasting":
                            try:
                                roaster.command("start")
                            except (ValueError, OSError) as error:
                                notice = str(error)
                                page = "Roast notice"
                            else:
                                page = "Roast"
                        if page == "Build a Profile" and builder is None:
                            builder = ProfileBuilder()
                elif action in ("next", "previous"):
                    # Include both header buttons when wrapping the selection.
                    delta = 1 if action == "next" else -1
                    selected = (selected + delta) % (len(MENU_ITEMS) + 2)
                else:
                    continue
            elif page == "Confirm shutdown":
                if action in ("next", "previous"):
                    confirm_power = not confirm_power
                elif action == "back" or (action == "select" and not confirm_power):
                    page = "Menu"
                elif action == "select":
                    previous = update_display(
                        display, draw_screen("Goodbye", selected, fonts), previous
                    )
                    # Leave the goodbye screen visible before requesting shutdown.
                    if simulator:
                        simulator.wait(5)
                        return
                    sleep(5)
                    backlight.off()
                    try:
                        subprocess.run(["systemctl", "--no-ask-password", "poweroff"], check=True)
                    except (OSError, subprocess.CalledProcessError) as error:
                        backlight.on()
                        print(f"Power off failed: {error}", flush=True)
                        page = "Shutdown failed"
                    else:
                        return
                else:
                    continue
            elif page == "Build a Profile":
                if not builder.handle(action):
                    # Keep unsaved edits available when the user comes back.
                    if builder.saved_name:
                        builder = None
                    page = "Menu"
            elif action == "back":
                page = "Menu"
            else:
                continue
            if page == "Select Roast Profile":
                frame = draw_profile_selection(available_profiles, profile_selected, fonts)
            elif page == "Roast notice":
                frame = draw_roast_notice(notice, fonts)
            elif page == "Roast":
                frame = draw_roast(roaster.status(), roast_selected, fonts)
            elif page == "Build a Profile":
                frame = draw_profile_builder((WIDTH, HEIGHT), builder, fonts)
            else:
                frame = draw_screen(
                    page, selected, fonts, confirm_power, sensors.enabled, wifi_status,
                )
            previous = update_display(display, frame, previous)


class LockedDisplay:
    def __init__(self, display, lock):
        self.display, self.lock = display, lock
        self.width, self.height = display.width, display.height

    def image(self, *args, **kwargs):
        # Thermocouple chip-select must stay exclusive during its SPI transfer.
        with self.lock:
            self.display.image(*args, **kwargs)

    def write(self, *args, **kwargs):
        # DOOM shares the same SPI lock and existing display connection.
        with self.lock:
            self.display.write(*args, **kwargs)


def draw_roast_notice(message, fonts, heading="Roast setup"):
    frame = Image.new("RGB", (WIDTH, HEIGHT), "#fffdf9")
    draw = ImageDraw.Draw(frame)
    draw.text((12, 18), heading, font=fonts[0], fill="#201a16")
    draw.multiline_text((12, 70), "\n".join(wrap(message, 25)), font=fonts[1], fill="#201a16", spacing=8)
    return frame


def draw_profile_selection(profiles, selected, fonts):
    if not profiles:
        return draw_roast_notice("No profiles saved yet.", fonts)
    frame = Image.new("RGB", (WIDTH, HEIGHT), "#fffdf9")
    draw = ImageDraw.Draw(frame)
    draw.text((12, 14), "Select profile", font=fonts[0], fill="#201a16")
    start = max(0, selected - 2)
    for index in range(start, min(len(profiles), start + 5)):
        y = 64 + 48 * (index - start)
        draw.rounded_rectangle((8, y, 231, y + 42), radius=8, fill="#824527" if index == selected else "#eae1d6")
        draw.text((14, y + 12), profiles[index]["name"][:25], font=fonts[1], fill="white" if index == selected else "#201a16")
    return frame


def roast_actions(status):
    state = status.get("state")
    if state == "complete":
        return (("acknowledge", "MAIN MENU"),)
    if state == "estop":
        return (("reset", "RESET E-STOP"),)
    if state == "fault":
        return (("stop", "RETRY COOLING"), ("estop", "E-STOP"))
    if state == "cooling":
        return (("stop", "STOP ROAST"), ("estop", "E-STOP"))
    return (("stop", "STOP ROAST"), ("first_crack", "FIRST CRACK"), ("estop", "E-STOP"))


def draw_roast(status, selected, fonts):
    state = status.get("state", "idle")
    alert = {"estop": "#ff0000", "cooling": "#ffff00", "complete": "#00ff00"}.get(state)
    color = alert or "#fffdf9"
    ink = "#000000" if alert else "#201a16"
    frame = Image.new("RGB", (WIDTH, HEIGHT), color)
    draw = ImageDraw.Draw(frame)
    draw.text((12, 10), state.upper(), font=fonts[0], fill=ink)
    elapsed = int(status.get("elapsed_s", 0))
    lines = [f"Stage {status.get('stage', 0)}/{status.get('stages', 0)}   {elapsed // 60}:{elapsed % 60:02}"]
    for key, label in (("inlet_c", "Inlet"), ("exhaust_c", "Exhaust")):
        value = status.get(key)
        lines.append(f"{label}: {value:.1f} C" if value is not None else f"{label}: unavailable")
    lines.append(f"Heat {status.get('heater_duty_percent', 0):.0f}%  Fan {status.get('fan_percent', 0):.0f}%")
    draw.multiline_text((12, 48), "\n".join(lines), font=fonts[1], fill=ink, spacing=5)
    message = "Cooling complete" if state == "complete" else status.get("message", "")
    draw.text((12, 151), message[:27], font=fonts[1], fill=ink)
    for index, (_, label) in enumerate(roast_actions(status)):
        y = 180 + index * 33
        draw.rounded_rectangle((10, y, 230, y + 29), radius=6, fill="#824527" if index == selected else "#eae1d6")
        draw.text((20, y + 6), label, font=fonts[1], fill="white" if index == selected else "#201a16")
    return frame


def stop_for_shutdown(signum, frame):
    # Let context managers turn off the backlight on a system shutdown.
    raise SystemExit(0)


if __name__ == "__main__":
    signal(SIGTERM, stop_for_shutdown)
    parser = ArgumentParser(description="Run the Cupstone display and dashboard.")
    parser.add_argument("--simulate", action="store_true", help="Use the local laptop simulator")
    parser.add_argument("--scale", type=int, choices=(1, 2, 3), default=2,
                        help="Desktop display magnification (default 2)")
    args = parser.parse_args()
    try:
        main(simulate=args.simulate, scale=args.scale)
    except KeyboardInterrupt:
        pass
