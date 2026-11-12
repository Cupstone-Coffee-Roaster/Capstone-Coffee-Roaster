from signal import pause
from gpiozero import Button, RotaryEncoder

knob = RotaryEncoder(17, 27, max_steps=0)
select = Button(22, pull_up=True, bounce_time=0.03)
back = Button(23, pull_up=True, bounce_time=0.03)

knob.when_rotated_clockwise = lambda: print("Clockwise", flush=True)
knob.when_rotated_counter_clockwise = lambda: print("Counterclockwise", flush=True)
select.when_pressed = lambda: print("Select", flush=True)
back.when_released = lambda: print("Back", flush=True)

pause()