import time
import board
import click
from adafruit_emc2101 import EMC2101

def prRed(s): print("\033[91m {}\033[00m".format(s))
def prGreen(s): print("\033[92m {}\033[00m".format(s))
def prYellow(s): print("\033[93m {}\033[00m".format(s))

# Initialize the fan controller
i2c = board.I2C()
fan = EMC2101(i2c)

print("Enter Fan Speed in PWM Duty Cycle %")
input_speed = int(input())
prGreen(f"Fan will spin at {str(input_speed)}% Speed")

print("Enter Cycle Time in Seconds")
input_time = int(input())
prGreen(f"Fan will spin for {str(input_time)} seconds")

if click.confirm('Do you want to continue?', default=True):
    prYellow(f"Fan spinning at {str(input_speed)}% for {str(input_time)} seconds")
    fan.manual_fan_speed = input_speed
    input_time_count = 0
    while input_time_count < input_time:
        print(f"Fan speed: {fan.fan_speed} RPM")
        input_time_count = input_time_count + 1
        time.sleep(1)

    # Shutdown fan
    fan.manual_fan_speed = 0
    print("Fan set to 0% PWM")
    prGreen("Spin Cycle Complete")
else:
    prRed("\033[1m" + "Operation aborted by user" + "\033[0m")