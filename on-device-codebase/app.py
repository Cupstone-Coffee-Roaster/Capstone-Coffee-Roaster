# This script runs the main roaster menu, controls logic, and launching of apps.
# This is also the script that runs on device boot.

from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
import runpy
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep

import board
import digitalio
from adafruit_rgb_display.st7789 import ST7789
from gpiozero import Button, DigitalInputDevice
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from profile_builder import ProfileBuilder
from screens import draw_profile_builder
from live_sensors import LiveThermocouples


WIDTH, HEIGHT = 240, 320
ROTATION = 180
SPI_HZ = 40_000_000
USE_BGR = False 
STATIC_DIR = ROOT / "web-server" / "static"
LOGO_PATH = STATIC_DIR / "img" / "cupstone-logo.png"
MENU_ITEMS = ("Select Roast Profile", "Build a Profile", "Begin Roasting", "Toggle Sensors")
SENSOR_SELECTION = MENU_ITEMS.index("Toggle Sensors")
POWER_SELECTION = len(MENU_ITEMS)
# Add a second (name, chip select) pair here when the outlet probe is wired.
THERMOCOUPLES = (("Thermocouple", board.D5),)
SENSOR_INTERVAL = 1.0


@contextmanager
def run_web_dashboard(sensors):
    try:
        from werkzeug.serving import make_server
        web = runpy.run_path(str(ROOT / "web-server" / "web-app.py"))["app"]
        web.config["CUPSTONE_SENSOR_SOURCE"] = lambda: sensors.sample
        server = make_server("0.0.0.0", 5000, web, threaded=True)
    except ImportError as error:
        print(f"Web dashboard unavailable: {error}. Install Flask in the app's Python environment.", flush=True)
        yield
        return
    except (OSError, SystemExit) as error:
        print(f"Web dashboard could not start on port 5000: {error}", flush=True)
        yield
        return

    thread = Thread(target=server.serve_forever, name="Cupstone web dashboard", daemon=True)
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def make_display():
    display = ST7789(
        board.SPI(),
        cs=None,  # Linux drives CE0 (physical pin 24).
        dc=digitalio.DigitalInOut(board.D25),
        rst=digitalio.DigitalInOut(board.D24),
        width=WIDTH,
        height=HEIGHT,
        baudrate=SPI_HZ,
    )
    display.write(0x20)  # Disable display inversion for this panel.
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

        # At a detent, both channels agree. The preceding state gives direction.
        if current[0] != current[1] or current == last_detent:
            return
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
        print(f"Font load failed in {fonts_dir}: {error}", flush=True)
        font = ImageFont.load_default()
        return font, font


def draw_header(frame, draw, heading, power_selected):
    # Match the web header's rotated bean, dark rim, and curved seam.
    bean = Image.new("RGBA", (128, 128))
    icon = ImageDraw.Draw(bean)
    icon.ellipse((27, 14, 100, 113), fill="#824527")
    icon.arc((27, 14, 100, 113), 288, 72, fill="#532b18", width=10)
    icon.arc((59, 30, 82, 97), 90, 270, fill="#532b18", width=8)
    bean = bean.rotate(-37, resample=Image.Resampling.BICUBIC)
    bean = bean.resize((32, 32), Image.Resampling.LANCZOS)
    frame.paste(bean, (12, 17), bean)
    draw.text((50, 22), "Cupstone", font=heading, fill="#201a16")

    draw.rounded_rectangle(
        (192, 14, 228, 50), radius=9, fill="#824527" if power_selected else "#eae1d6"
    )
    ink = "#fffdf9" if power_selected else "#201a16"
    draw.arc((202, 24, 218, 41), 305, 595, fill=ink, width=2)
    draw.line((210, 21, 210, 32), fill=ink, width=2)


def draw_screen(page, selected, fonts, confirm_power=False, sensors_enabled=False):
    frame = Image.new("RGB", (WIDTH, HEIGHT), "#fffdf9")
    draw = ImageDraw.Draw(frame)
    heading, body = fonts

    if page in ("Menu", "Confirm shutdown"):
        draw_header(frame, draw, heading, selected == POWER_SELECTION)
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
            if index == SENSOR_SELECTION:
                draw.ellipse(
                    (202, top + 14, 218, top + 30),
                    fill="#258453" if sensors_enabled else "#bc3f48",
                    outline="#fffdf9",
                )
        if page == "Confirm shutdown":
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
        bounds = ImageChops.difference(previous, frame).getbbox()
        if bounds is not None:
            left, top, _, _ = bounds
            display.image(frame.crop(bounds), x=left, y=top)
    return frame



def main():
    with LiveThermocouples(THERMOCOUPLES) as sensors, run_web_dashboard(sensors):
        run_menu(sensors)


def run_menu(sensors):
    events = Queue()
    display = make_display()
    fonts = load_fonts()
    page = "Menu"
    selected = 0
    confirm_power = False
    builder = None
    next_sample = 0.0

    with (
        DigitalInputDevice(17, pull_up=True) as a,
        DigitalInputDevice(27, pull_up=True) as b,
        Button(22, pull_up=True, bounce_time=0.03) as select,
        Button(3, pull_up=True, bounce_time=0.03) as back,
    ):
        watch_encoder(a, b, events)
        select.when_pressed = lambda: events.put("select")
        back.when_released = lambda: events.put("back")

        previous = update_display(display, draw_screen(page, selected, fonts))
        # Callbacks queue input while this thread owns the UI and display.
        while True:
            if sensors.enabled and monotonic() >= next_sample:
                sensors.poll()
                next_sample = monotonic() + SENSOR_INTERVAL
            try:
                timeout = max(0, next_sample - monotonic()) if sensors.enabled else None
                action = events.get(timeout=timeout)
            except Empty:
                continue
            if page == "Menu":
                if action == "select":
                    if selected == POWER_SELECTION:
                        page = "Confirm shutdown"
                        confirm_power = False
                    elif selected == SENSOR_SELECTION:
                        sensors.toggle()
                        next_sample = 0.0
                    else:
                        page = MENU_ITEMS[selected]
                        if page == "Build a Profile" and builder is None:
                            builder = ProfileBuilder()
                elif action in ("next", "previous"):
                    delta = 1 if action == "next" else -1
                    selected = (selected + delta) % (len(MENU_ITEMS) + 1)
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
                    sleep(5)
                    try:
                        subprocess.run(["systemctl", "--no-ask-password", "poweroff"], check=True)
                    except (OSError, subprocess.CalledProcessError) as error:
                        print(f"Power off failed: {error}", flush=True)
                        page = "Shutdown failed"
                    else:
                        return
                else:
                    continue
            elif page == "Build a Profile":
                if not builder.handle(action):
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
                frame = draw_screen(page, selected, fonts, confirm_power, sensors.enabled)
            previous = update_display(display, frame, previous)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
