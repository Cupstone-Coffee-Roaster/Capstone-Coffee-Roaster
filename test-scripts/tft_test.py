import board
import digitalio
from adafruit_rgb_display.st7789 import ST7789
from PIL import Image, ImageDraw

width, height = 240, 320

spi = board.SPI()
dc = digitalio.DigitalInOut(board.D25)     # Physical pin 22
reset = digitalio.DigitalInOut(board.D24)  # Physical pin 18

display = ST7789(
    spi,
    cs=None,  # Linux drives CE0 on physical pin 24 through /dev/spidev0.0.
    dc=dc,
    rst=reset,
    width=width,
    height=height,
    baudrate=4_000_000,
)

display.write(0x20)  # INVOFF

from pathlib import Path
from PIL import Image, ImageOps

logo_path = Path.home() / "repo/Capstone-Coffee-Roaster/web-server/static/img/cupstone-logo.png"

with Image.open(logo_path) as source:
    logo = ImageOps.contain(source.convert("RGBA"), (width, height))

frame = Image.new("RGB", (width, height), "white")
x = (width - logo.width) // 2
y = (height - logo.height) // 2
frame.paste(logo, (x, y), logo.getchannel("A"))

display.image(frame, rotation=180)