# Stream DOOM frames using the main app's display and controls.
from os import read
import struct
import subprocess
from queue import Empty
from select import select
from time import monotonic


REVERSE_KNOB = False
QUIT_HOLD_SECONDS = 3.0
FRAME_WIDTH, FRAME_HEIGHT = 240, 180
FRAME_BYTES = FRAME_WIDTH * FRAME_HEIGHT * 2


def play(engine, wad, display, events, should_stop=None):
    x = (display.width - FRAME_WIDTH) // 2
    y = (display.height - FRAME_HEIGHT) // 2
    display.write(0x2A, struct.pack(">HH", x, x + FRAME_WIDTH - 1))
    display.write(0x2B, struct.pack(">HH", y, y + FRAME_HEIGHT - 1))

    command = [str(engine), "-iwad", str(wad), "-nosound", "-warp", "1", "1"]
    stopped = False
    back_pressed_at = None
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as doom:
        frame = bytearray()
        try:
            while not stopped:
                if should_stop and should_stop():
                    stopped = True
                    break
                pending = bytearray()
                while True:
                    try:
                        action = events.get_nowait()
                    except Empty:
                        break
                    if action == "select":
                        pending.extend(b"U")
                    elif action in ("next", "previous"):
                        clockwise = (action == "next") != REVERSE_KNOB
                        pending.extend(b"R" if clockwise else b"L")
                    elif action == "back_pressed":
                        back_pressed_at = monotonic()
                        pending.extend(b"Ff")
                    elif action == "back":
                        back_pressed_at = None
                if back_pressed_at is not None and monotonic() - back_pressed_at >= QUIT_HOLD_SECONDS:
                    stopped = True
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
        if status and not stopped:
            raise RuntimeError(f"Doom exited with status {status}. See the engine output above.")


if __name__ == "__main__":
    raise SystemExit("Start app.py and press Back five times from the main menu to play DOOM.")
