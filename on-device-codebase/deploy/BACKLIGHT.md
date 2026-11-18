# Display backlight

Connect the display module's backlight control input (BL or BLK) to BCM GPIO18,
physical pin 12. Keep the display's existing power and ground connections.
Remove any direct 3.3 V connection to the backlight control input before connecting
it to GPIO18. This assumes a 3.3 V logic control input; a raw LED power connection
needs a suitable driver rather than direct GPIO power.

`app.py` defines `BACKLIGHT_PIN = 18` and `BACKLIGHT_ACTIVE_HIGH = True`.
If your module uses an active-low control input, set `BACKLIGHT_ACTIVE_HIGH` to
`False`.

The app draws its first frame before switching the backlight on. Confirmed
shutdown shows Goodbye for five seconds, then switches the backlight off before
requesting poweroff. If poweroff fails, the backlight switches back on to show
the error. Normal app exit, Ctrl+C and a service stop also turn it off. SIGTERM
from system shutdown is handled so the same cleanup runs. The laptop simulator
continues to run without claiming a GPIO.

## Keeping the display dark after shutdown

The Pi still powers its 3.3 V rail after shutdown. Linux can also release the GPIO
when the process exits, so software alone cannot guarantee the control input's
voltage after shutdown. For the default active-high module, a 10 kΩ pull-down
resistor between the backlight control input and GND keeps the input low when
GPIO18 is released. If it still lights after shutdown, check the module's own
pull-up circuit and confirm that BL is a logic input.

