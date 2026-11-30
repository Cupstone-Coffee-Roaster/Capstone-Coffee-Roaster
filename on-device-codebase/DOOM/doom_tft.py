import argparse
from contextlib import ExitStack
from os import read
import struct
import subprocess
from pathlib import Path
from queue import Empty, SimpleQueue
from select import select
from threading import Event


SPI_HZ = 40_000_000
USE_BGR = False
REVERSE_KNOB = False
FRAME_WIDTH, FRAME_HEIGHT = 240, 180
FRAME_BYTES = FRAME_WIDTH * FRAME_HEIGHT * 2


def play(engine, wad, display=None, events=None, should_stop=None):
    inputs = SimpleQueue()
    stop = Event()
    standalone = display is None
    with ExitStack() as hardware:
        # A standalone launch opens GPIO. The main app passes its existing devices.
        if display is None:
            import board
            import digitalio
            from adafruit_rgb_display.st7789 import ST7789
            from gpiozero import Button, DigitalInputDevice

            spi = hardware.enter_context(board.SPI())
            dc = hardware.enter_context(digitalio.DigitalInOut(board.D25))
            reset = hardware.enter_context(digitalio.DigitalInOut(board.D24))
            a = hardware.enter_context(DigitalInputDevice(17, pull_up=True))
            b = hardware.enter_context(DigitalInputDevice(27, pull_up=True))
            quit_button = hardware.enter_context(Button(22, pull_up=True, bounce_time=0.03))
            fire = hardware.enter_context(Button(3, pull_up=True, bounce_time=0.03))
            display = ST7789(spi, cs=None, dc=dc, rst=reset, baudrate=SPI_HZ)
            display.write(0x20)
            if USE_BGR:
                display.write(0x36, b"\xc8")
            display.fill(0)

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

        x = (display.width - FRAME_WIDTH) // 2
        y = (display.height - FRAME_HEIGHT) // 2
        display.write(0x2A, struct.pack(">HH", x, x + FRAME_WIDTH - 1))
        display.write(0x2B, struct.pack(">HH", y, y + FRAME_HEIGHT - 1))

        command = [str(engine), "-iwad", str(wad), "-nosound", "-warp", "1", "1"]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as doom:
            frame = bytearray()
            try:
                while not stop.is_set():
                    if should_stop and should_stop():
                        stop.set()
                        break
                    pending = bytearray()
                    if events is not None:
                        while True:
                            try:
                                action = events.get_nowait()
                            except Empty:
                                break
                            if action == "select":
                                stop.set()
                                break
                            if action in ("next", "previous"):
                                clockwise = (action == "next") != REVERSE_KNOB
                                pending.extend(b"R" if clockwise else b"L")
                            elif action == "back":
                                # The app queues Back on release, so send a short shot.
                                pending.extend(b"Ff")
                    if stop.is_set():
                        break
                    while True:
                        try:
                            pending.extend(inputs.get_nowait())
                        except Empty:
                            break
                    if pending:
                        doom.stdin.write(pending)
                        doom.stdin.flush()
                    # Keep quit and E-stop responsive if the engine stops drawing.
                    if not select([doom.stdout], [], [], 0.1)[0]:
                        continue
                    chunk = read(doom.stdout.fileno(), FRAME_BYTES - len(frame))
                    if not chunk:
                        break
                    frame.extend(chunk)
                    if len(frame) == FRAME_BYTES:
                        display.write(0x2C, bytes(frame))
                        frame.clear()
            except BrokenPipeError:
                pass
            finally:
                if doom.poll() is None:
                    doom.terminate()
                try:
                    status = doom.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    doom.kill()
                    status = doom.wait()
            if status and not stop.is_set():
                raise RuntimeError(f"Doom exited with status {status}. See the engine output above.")
        if standalone:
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
    except RuntimeError as error:
        raise SystemExit(str(error))
