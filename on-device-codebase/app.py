# This script runs the main roaster menu, controls logic, and launching of apps.

from pathlib import Path
from queue import Queue

import board
import digitalio
from adafruit_rgb_display.st7789 import ST7789
from gpiozero import Button, DigitalInputDevice
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps


WIDTH, HEIGHT = 240, 320
ROTATION = 180
SPI_HZ = 40_000_000
USE_BGR = False 
LOGO_PATH = (
    Path.home() / "repo/Capstone-Coffee-Roaster/web-server/static/img/cupstone-logo.png"
)
MENU_ITEMS = ("Select Roast Profile", "Build a Profile", "Begin Roasting", "View Data Logs")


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
    fonts_dir = Path(__file__).resolve().parents[1] / "web-server" / "static" / "fonts"

    try:
        heading = ImageFont.truetype(
            str(fonts_dir / "LeagueSpartan-VariableFont_wght.ttf"), 24
        )
        body = ImageFont.truetype(
            str(fonts_dir / "Quicksand-VariableFont_wght.ttf"), 16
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

def draw_crisp_text(frame, draw, position, text, font, color, strength=1.35):
    left, top, right, bottom = draw.textbbox(position, text, font=font)
    mask = Image.new("L", (right - left, bottom - top))
    x, y = position
    ImageDraw.Draw(mask).text((x - left, y - top), text, font=font, fill=255)

    def sharpen(coverage):
        adjusted = 128 + strength * (coverage - 128)
        return max(0, min(255, round(adjusted)))

    frame.paste(color, (left, top, right, bottom), mask.point(sharpen))

def draw_screen(page, selected, fonts):
    frame = Image.new("RGB", (WIDTH, HEIGHT), "#fffdf9")
    draw = ImageDraw.Draw(frame)
    heading, body = fonts

    if page == "Menu":
        draw.text((16, 22), "Cupstone", font=heading, fill="#201a16")
        for index, label in enumerate(MENU_ITEMS):
            top = 86 + 56 * index
            active = index == selected
            draw.rounded_rectangle(
                (12, top, WIDTH - 13, top + 44),
                radius=12,
                fill="#824527" if active else "#eae1d6",
            )
            draw_crisp_text(
                frame, draw, (24, top + 11), label, body,
                "#fffdf9" if active else "#201a16",
            )
    elif page == "Show logo":
        frame.paste("white", (0, 0, WIDTH, HEIGHT))
        try:
            with Image.open(LOGO_PATH) as source:
                logo = ImageOps.contain(source.convert("RGBA"), (WIDTH - 24, HEIGHT - 56))
            position = ((WIDTH - logo.width) // 2, (HEIGHT - 36 - logo.height) // 2)
            frame.paste(logo, position, logo.getchannel("A"))
        except OSError as error:
            print(f"Could not open logo: {error}", flush=True)
            draw.text((16, 112), "Could not open logo", font=body, fill="white")
            draw.text((16, 140), "Check the terminal", font=body, fill="#c4cbd2")
    else:
        for index, color in enumerate(("red", "green", "blue")):
            top = 16 + 86 * index
            draw.rectangle((12, top, WIDTH - 13, top + 72), fill=color)

    if page != "Menu":
        draw.text((16, 289), "K0  Back", font=body, fill="white")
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
    events = Queue()
    display = make_display()
    fonts = load_fonts()
    page = "Menu"
    selected = 0

    with (
        DigitalInputDevice(17, pull_up=True) as a,
        DigitalInputDevice(27, pull_up=True) as b,
        Button(22, pull_up=True, bounce_time=0.03) as select,
        Button(23, pull_up=True, bounce_time=0.03) as back,
    ):
        watch_encoder(a, b, events)
        select.when_pressed = lambda: events.put("select")
        back.when_released = lambda: events.put("back")

        previous = update_display(display, draw_screen(page, selected, fonts))
        # Callbacks queue input while this thread owns the UI and display.
        while True:
            action = events.get()
            if page == "Menu":
                if action == "select":
                    page = MENU_ITEMS[selected]
                elif action in ("next", "previous"):
                    delta = 1 if action == "next" else -1
                    selected = (selected + delta) % len(MENU_ITEMS)
                else:
                    continue
            elif action == "back":
                page = "Menu"
            else:
                continue
            previous = update_display(display, draw_screen(page, selected, fonts), previous)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass