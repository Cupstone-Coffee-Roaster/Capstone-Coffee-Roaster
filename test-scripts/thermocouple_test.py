import csv
import time
from datetime import datetime, timezone
from pathlib import Path

import adafruit_max31855
import board
import digitalio

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
SAMPLE_INTERVAL = 0.2


def main():
    spi = board.SPI()
    with digitalio.DigitalInOut(board.D5) as cs:
        thermocouple = adafruit_max31855.MAX31855(spi, cs)
        DATA_DIR.mkdir(exist_ok=True)
        started_at = datetime.now(timezone.utc)
        log_path = DATA_DIR / f"thermocouple-{started_at:%Y%m%dT%H%M%S.%fZ}.csv"

        with log_path.open("x", newline="", encoding="utf-8") as log:
            writer = csv.writer(log)
            writer.writerow(["timestamp_utc", "temperature_c", "temperature_f"])
            log.flush()

            next_sample = time.monotonic()
            last_error = None
            while True:
                try:
                    temperature_c = thermocouple.temperature
                except (RuntimeError, OSError) as exc:
                    error = str(exc) or type(exc).__name__
                    if error != last_error:
                        print(f"Thermocouple read failed: {error}", flush=True)
                    last_error = error
                else:
                    last_error = None
                    sampled_at = datetime.now(timezone.utc)
                    temperature_f = temperature_c * 9 / 5 + 32
                    writer.writerow([
                        sampled_at.isoformat(timespec="milliseconds"),
                        temperature_c,
                        round(temperature_f, 3),
                    ])
                    log.flush()
                    print(f"Temperature: {temperature_c} C {temperature_f} F", flush=True)

                next_sample += SAMPLE_INTERVAL
                delay = next_sample - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                else:
                    next_sample = time.monotonic()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
