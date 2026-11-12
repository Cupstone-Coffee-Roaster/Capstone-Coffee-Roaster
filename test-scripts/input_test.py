from signal import pause
from gpiozero import Button, DigitalInputDevice

select = Button(22, pull_up=True, bounce_time=0.03)
back = Button(23, pull_up=True, bounce_time=0.03)
a = DigitalInputDevice(17, pull_up=True)
b = DigitalInputDevice(27, pull_up=True)

previous = (a.value, b.value)
last_detent = previous if previous[0] == previous[1] else None

def read_knob():
    global previous, last_detent

    current = (a.value, b.value)
    prior = previous
    previous = current

    # On a half-step encoder, both signals match at each detent.
    if current[0] != current[1] or current == last_detent:
        return

    if last_detent is not None and prior[0] != prior[1]:
        clockwise = prior[0] == current[0]
        print("Clockwise" if clockwise else "Counterclockwise", flush=True)

    last_detent = current

for channel in (a, b):
    channel.when_activated = read_knob
    channel.when_deactivated = read_knob

select.when_pressed = lambda: print("Select", flush=True)
back.when_released = lambda: print("Back", flush=True)

pause()