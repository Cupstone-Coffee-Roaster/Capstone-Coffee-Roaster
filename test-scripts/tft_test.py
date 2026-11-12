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

image = Image.new("RGB", (width, height), "black")
draw = ImageDraw.Draw(image)

draw.rectangle((0, 0, width - 1, height - 1), outline="white", width=2)
draw.text((12, 16), "ST7789 OK - 240 x 320", fill="white")

for index, color in enumerate(("red", "green", "blue")):
    top = 48 + index * 86
    draw.rectangle((12, top, width - 13, top + 74), fill=color)

display.image(image)
print("Test pattern sent.")