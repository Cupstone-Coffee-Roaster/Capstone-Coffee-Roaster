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


WIDTH, HEIGHT = 240, 320
ROTATION = 180
SPI_HZ = 40_000_000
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
# Add a second (name, chip select) pair here when the outlet probe is wired.
THERMOCOUPLES = (("Thermocouple", 5),)
SENSOR_INTERVAL = 1.0
WIFI_STATUS_PATH = Path("/run/cupstone-wifi/status.json")


@contextmanager
def run_web_dashboard(sensors, simulator=None):
    try:
        # Load the web app and give it access to the latest sensor readings.
        from werkzeug.serving import make_server
        web = runpy.run_path(str(ROOT / "web-server" / "web-app.py"))["app"]
        web.config["CUPSTONE_SENSOR_SOURCE"] = lambda: sensors.sample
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
        with Simulator(ROOT, scale) as desktop, run_web_dashboard(desktop.sensors, desktop):
            run_menu(desktop.sensors, desktop)
        return

    import board
    from live_sensors import LiveThermocouples

    probes = tuple((name, getattr(board, f"D{pin}")) for name, pin in THERMOCOUPLES)
    with LiveThermocouples(probes) as sensors, run_web_dashboard(sensors):
        run_menu(sensors)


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
        back.when_released = lambda: events.put("back")
        yield


def run_menu(sensors, simulator=None):
    events = simulator if simulator else Queue()
    display = simulator if simulator else make_display()
    wifi_read = simulator.read_wifi_status if simulator else read_wifi_status
    wifi_request = simulator.request_wifi_setup if simulator else request_wifi_setup
    fonts = load_fonts()
    page = "Menu"
    selected = 0
    confirm_power = False
    builder = None
    next_sample = 0.0
    wifi_status = {}
    next_wifi_check = 0.0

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
            if sensors.enabled and monotonic() >= next_sample:
                sensors.poll()
                next_sample = monotonic() + SENSOR_INTERVAL
            try:
                # Wait for input until the next sensor reading is due.
                timeout = max(0, next_sample - monotonic()) if sensors.enabled else None
                if page == "Wi-Fi setup":
                    wifi_timeout = max(0, next_wifi_check - monotonic())
                    timeout = min(timeout, wifi_timeout) if timeout is not None else wifi_timeout
                action = events.get(timeout=timeout)
            except Empty:
                continue
            if page == "Menu":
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
                        sensors.toggle()
                        next_sample = 0.0
                    else:
                        page = MENU_ITEMS[selected]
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
            if page == "Build a Profile":
                frame = draw_profile_builder((WIDTH, HEIGHT), builder, fonts)
            else:
                frame = draw_screen(
                    page, selected, fonts, confirm_power, sensors.enabled, wifi_status,
                )
            previous = update_display(display, frame, previous)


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
