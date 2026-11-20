import time
import board
import digitalio

# Initialize GPIO 17 as a digital output
relay = digitalio.DigitalInOut(board.D16)
relay.direction = digitalio.Direction.OUTPUT

while True:
    # Turn relay ON (Note: Many relay modules are "active-low", meaning
    # False turns the relay ON and True turns it OFF)
    relay.value = True
    print("Relay state: True")
    time.sleep(2.0)

    relay.value = False
    print("Relay state: False")
    time.sleep(2.0)
