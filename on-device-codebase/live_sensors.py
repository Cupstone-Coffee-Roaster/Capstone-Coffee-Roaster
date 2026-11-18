# Read MAX31855 probes on the shared SPI bus.

from contextlib import ExitStack
from time import time

from digitalio import DigitalInOut


def read_temperature(spi, chip_select):
    # Select one probe and release it even if the read fails.
    chip_select.value = False
    try:
        data = spi.readbytes(4)
    finally:
        chip_select.value = True
    if len(data) != 4:
        raise RuntimeError("Incomplete thermocouple reading")
    word = int.from_bytes(bytes(data), "big")
    if word & 0x20008:  # The MAX31855 always sends zero for reserved bits 17 and 3.
        raise RuntimeError("Invalid thermocouple reading")
    if word & 0x10007:
        if word & 1:
            raise RuntimeError("Thermocouple is disconnected")
        raise RuntimeError("Thermocouple fault")
    # The signed temperature is reported in quarter degrees Celsius.
    quarter_degrees = int.from_bytes(bytes(data[:2]), "big", signed=True) >> 2
    return quarter_degrees / 4


class LiveThermocouples:
    def __init__(self, probes):
        self.probes = probes
        self.stack = ExitStack()
        self.channels = {}
        self.pin_errors = {}
        self.spi = None
        self.enabled = False
        self.sample = {"timestamp_ms": round(time() * 1000), "enabled": False, "thermocouples": [{"name": name} for name, _ in probes]}

    def __enter__(self):
        for name, pin in self.probes:
            try:
                cs = self.stack.enter_context(DigitalInOut(pin))
                # Keep each probe deselected until it is read.
                cs.switch_to_output(value=True)
            except (OSError, RuntimeError, ValueError) as error:
                self.pin_errors[name] = str(error) or type(error).__name__
            else:
                self.channels[name] = cs
        return self

    def __exit__(self, *exc):
        try:
            self.close_spi()
        finally:
            self.stack.close()

    def close_spi(self):
        if self.spi is not None:
            self.spi.close()
            self.spi = None

    def toggle(self):
        self.enabled = not self.enabled
        # Clear old readings when switching modes.
        self.sample = {
            "timestamp_ms": round(time() * 1000),
            "enabled": self.enabled,
            "thermocouples": [{"name": name} for name, _ in self.probes],
        }
        if not self.enabled:
            self.close_spi()

    def poll(self):
        if not self.enabled:
            return
        spi_error = None
        if self.spi is None and self.channels:
            try:
                import spidev
                self.spi = spidev.SpiDev()
                # Use the CE1 device so kernel-controlled CE0 stays high.
                # The probes retain their own GPIO chip-select wires.
                self.spi.open(0, 1)
                self.spi.mode = 0
                self.spi.max_speed_hz = 500_000
            except ImportError:
                spi_error = "Install spidev in the display app's Python environment"
            except OSError as error:
                spi_error = f"Cannot open /dev/spidev0.1: {error}"
                self.close_spi()

        # Report each probe separately so one fault does not hide other readings.
        readings = []
        for name, _ in self.probes:
            reading = {"name": name}
            error = self.pin_errors.get(name) or spi_error
            if not error:
                try:
                    temperature = read_temperature(self.spi, self.channels[name])
                except (OSError, RuntimeError) as exc:
                    error = str(exc)
                else:
                    reading.update(temperature_c=temperature, temperature_f=temperature * 9 / 5 + 32)
            if error:
                reading["error"] = error
            readings.append(reading)

        # Keep the first reading at the top level for the dashboard.
        primary = {key: value for key, value in readings[0].items() if key != "name"} if readings else {}
        # Publish the complete sample for the dashboard thread.
        self.sample = {"timestamp_ms": round(time() * 1000), "enabled": True, "thermocouples": readings, **primary}
