import argparse
import struct
import subprocess
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event

import board
import digitalio
from adafruit_rgb_display.st7789 import ST7789
from gpiozero import Button, DigitalInputDevice


SPI_HZ = 12_000_000
USE_BGR = False
REVERSE_KNOB = False
FRAME_WIDTH, FRAME_HEIGHT = 240, 180
FRAME_BYTES = FRAME_WIDTH * FRAME_HEIGHT * 2


def play(engine, wad):
    inputs = SimpleQueue()
    stop = Event()
    with (
        board.SPI() as spi,
        digitalio.DigitalInOut(board.D25) as dc,
        digitalio.DigitalInOut(board.D24) as reset,
        DigitalInputDevice(17, pull_up=True) as a,
        DigitalInputDevice(27, pull_up=True) as b,
        Button(22, pull_up=True, bounce_time=0.03) as quit_button,
        Button(23, pull_up=True, bounce_time=0.03) as fire,
    ):
        display = ST7789(spi, cs=None, dc=dc, rst=reset, baudrate=SPI_HZ)
        display.write(0x20)  # Disable inversion on this panel.
        if USE_BGR:
            display.write(0x36, b"\xc8")
        display.fill(0)

        x = (display.width - FRAME_WIDTH) // 2
        y = (display.height - FRAME_HEIGHT) // 2
        display.write(0x2A, struct.pack(">HH", x, x + FRAME_WIDTH - 1))
        display.write(0x2B, struct.pack(">HH", y, y + FRAME_HEIGHT - 1))

        previous = (a.value, b.value)
        detent = previous if previous[0] == previous[1] else None

        def turn():
            nonlocal previous, detent
            prior, previous = previous, (a.value, b.value)
            if previous[0] != previous[1] or previous == detent:
                return
            if detent is not None and prior[0] != prior[1]:
                clockwise = (prior[0] == previous[0]) != REVERSE_KNOB
                inputs.put(b"R" if clockwise else b"L")
            detent = previous

        for channel in (a, b):
            channel.when_activated = channel.when_deactivated = turn
        fire.when_pressed = lambda: inputs.put(b"F")
        fire.when_released = lambda: inputs.put(b"f")
        quit_button.when_pressed = stop.set

        command = [str(engine), "-iwad", str(wad), "-nosound", "-warp", "1", "1"]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as doom:
            end_of_stream = False
            try:
                while not stop.is_set():
                    frame = doom.stdout.read(FRAME_BYTES)
                    if len(frame) != FRAME_BYTES:
                        end_of_stream = True
                        break
                    display.write(0x2C, frame)
                    pending = bytearray()
                    while True:
                        try:
                            pending.extend(inputs.get_nowait())
                        except Empty:
                            break
                    if pending:
                        doom.stdin.write(pending)
                        doom.stdin.flush()
            except BrokenPipeError:
                end_of_stream = True
            finally:
                if not end_of_stream and doom.poll() is None:
                    doom.terminate()
            status = doom.wait()
            if status and not stop.is_set():
                raise SystemExit(f"Doom exited with status {status}. See the engine output above.")
        display.fill(0)


if __name__ == "__main__":
    default_wad = Path(__file__).with_name("doom1.wad")
    if not default_wad.is_file():
        default_wad = Path("/usr/share/games/doom/freedoom1.wad")
    parser = argparse.ArgumentParser(description="Run Doom on the Cupstone SPI TFT.")
    parser.add_argument(
        "wad", nargs="?", type=Path, default=default_wad,
        help="Doom IWAD (defaults to a nearby doom1.wad or system Freedoom Phase 1)",
    )
    parser.add_argument(
        "--engine", type=Path, default=Path(__file__).with_name("doom-tft")
    )
    args = parser.parse_args()
    engine = args.engine.expanduser().resolve()
    wad = args.wad.expanduser().resolve()
    if not engine.is_file():
        parser.error(f"Engine not found: {engine}. Build doom-tft first.")
    if not wad.is_file():
        parser.error(f"IWAD not found: {wad}. Supply a WAD path or install freedoom.")
    try:
        play(engine, wad)
    except KeyboardInterrupt:
        pass
