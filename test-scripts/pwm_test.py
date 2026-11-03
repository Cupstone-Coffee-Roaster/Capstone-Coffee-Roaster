import time
import board
from adafruit_emc2101 import EMC2101

# Initialize the fan controller
i2c = board.I2C()
fan = EMC2101(i2c)

# Test different PWM duty cycles
for speed in [25, 50, 75, 100]:
    print(f"Setting PWM to {speed}%")
    fan.manual_fan_speed = speed

    time.sleep(5)

    # Read RPM if tachometer is connected
    print(f"Measured RPM: {fan.fan_speed}")

# Leave the fan at 100% duty cycle
fan.manual_fan_speed = 100
print("Fan set to 100% PWM")

# Wait for 1 minute
time.sleep(60)

# Shutdown fan
fan.manual_fan_speed = 0
print("Fan set to 0% PWM")