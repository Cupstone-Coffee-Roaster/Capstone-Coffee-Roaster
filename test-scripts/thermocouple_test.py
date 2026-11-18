import time

import adafruit_max31855
import board
import digitalio

SAMPLE_INTERVAL = 0.2


def main():
    spi = board.SPI()
    with digitalio.DigitalInOut(board.D5) as cs:
        thermocouple = adafruit_max31855.MAX31855(spi, cs)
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
                temperature_f = temperature_c * 9 / 5 + 32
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
