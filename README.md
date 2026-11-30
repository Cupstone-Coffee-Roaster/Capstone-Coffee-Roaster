# Capstone-Coffee-Roaster
UML Fall 2026 Capstone - Coffee Roaster Code Database

## Technical Specifications:

**Controller:** Raspberry Pi 3 Model B+

**Primary Language:** Python/CircuitPython

**Other Languages:** HTML, CSS, & JS used for web server, MATLAB used for control modeling and preliminary roast profile building.

**Display/Controls:** TFT Display with Rotary Encoder & Button

**Sensor Hardware:**
- 2x Adafruit MAX31855 K-Type Thermocouple Boards with Stainless Steel tipped thermocouples.
- Adafruit MOSFET Driver 5648
- Adafruit Power Relay Featherwing 3191

**Additional Hardware:**
- AC-DC 24V Meanwell Power Supply
- DC-DC 24V-5V Converter
- IEC Power Socket

This repository is the entire codebase for the capstone, including testing scripts, configuration scripts, interactive MATLAB code, the final program, and the web server and PWA (Progressive Web App).

The repository is organized into sub-directories to organize all of these fragmented parts for easy viewing and editing.

## Software Overview
The backbone of the coffee roaster is built using Python. The roaster runs two interfaces in parallel for the user to interact with, the on-device interface *(usable through the TFT display, rotary encoder, and button)*, and the web app *(Usable from any web browser, and downloadeable as an app on most modern devices)*.

The roaster runs off of one "mega-script", `app.py`. This script runs the main menu on the device, activates the web-server, and activates other roaster function scripts as they are called by the user.

### On Device Interface
The on device interface uses the Python library Pillow `PIL` to draw all user interface elements on the display. The primary design goal with the on-device interface is to provide all critical functionality on-device without cramming excess information onto the small display. Non-essential information is instead viewable in the web-app.

### Web App
The web app uses the Python library Flask `flask` to start a small web server on the device that gets served over a cloudflare tunnel. Cloudflare tunnels allow a website to be accessible over the internet using cloudflare's proxy service to protect the device from malicious actors. The tunnel utilizes Zero-Trust to ensure that only students and faculty with a UML email address are able to access the coffee roaster's interface. The web app is entirely made using HTML, CSS, and Javascript using a standard static+templates file structure for serving static stylesheets, images, fonts, and javascript snippets for each page, alongside the HTML templates for each webpage. This is standard formatting for websites served over flask web servers.

### Roast Controller
`roaster.py` manages the roast state, PID, relay window and cooling checks. `app.py` starts that controller and gives the display and Flask app the same controller instance. Sensor reads and display transfers share a lock because both use SPI.

Settings are located in `on-device-codebase/roaster_settings.json`. Real GPIO outputs are disabled by default with `hardware_enabled: false`.

Both thermocouples must provide healthy readings before starting a roast.

The Power Relay FeatherWing is driven active-high. The roaster uses its normally-open contact arrangement so de-energizing the relay removes heater power. The FeatherWing 3191 is a mechanical relay. The program uses 30-second duty windows with at least 2-second normal pulses and off gaps. Heater demand is latched at the start of each window. An above-target reading cuts the rest of the pulse; stop and fault commands always cut heat immediately.


### Commissioning Checklist
Before setting `hardware_enabled` to true, the following must be checked:

1. Wire and verify the exhaust probe; check the order and accuracy of both probes.
2. With heater power disconnected, verify that OFF really opens the heater circuit, and test STOP ROAST and E-STOP from both interfaces.
3. Verify fan startup and full cooling airflow. The 100 Hz PWM setting and minimum 30% command are trial settings, adjust them for the motor before heating. There is no tachometer or airflow feedback.

### Roast sequence and controls

Select a profile on the display or dashboard, then choose Begin roast. Profile temperatures are inlet air targets in °C. The target ramps linearly between points; fan percentage holds until the next point. The PID uses only the inlet reading. Exhaust is used for fault/temperature checks, the optional calibrated estimate and cooling, rather than as a second PID feedback temperature.

PID output is a 0–80% demand by default, with anti-windup and derivative on the measurement. The mechanical relay converts that demand into on-time within its window. Profiles have their own end time. The independent maximum roast duration is 3600 seconds including any extension, measured after fan preflow.

- STOP ROAST removes heat and starts cooling at 100% fan.
- FIRST CRACK records an elapsed-time marker. It does not affect control.
- E-STOP removes heat and fan and latches. The same button changes to RESET E-STOP. Selecting it starts cooling, never heating. The screen flashes red while latched.
- Faults remove heat and run the fan at 100%. A sensor fault cannot declare cooling complete. Restore the fault and reset to return to supervised cooling.

The two interfaces share state. The display shows phase/stage, elapsed time, temperatures, heater demand and fan command. Yellow flashes mean cooling; green flashes mean completion.

Cooling requires both readings at or below 40 °C, within 5 °C of each other, continuously for 30 seconds, and at least 60 seconds of fan cooling. These are initial settings. Equal readings alone are not enough because both can be hot. An exhaust sensor cannot prove every bean or surface is safe to touch; validate these thresholds against actual bean/chamber temperatures before relying on the ready-to-remove indication.

Sensor samples are taken about once per second and the controller checks outputs about every 0.1 seconds. Faulty readings, temperature limits and delayed control updates over 3 seconds prevent further heating. Software timing is not hard real time. Normal process exit, Ctrl+C and system shutdown remove both outputs. They cannot continue cooling after power removal; normally STOP ROAST and finish cooling before shutting down the Pi. No roast resumes automatically after reboot.

### Estimated bean temperature and roast end time

The estimate is disabled by default until calibration. Raw exhaust temperature is not bean temperature and temperature difference alone does not measure heat flow. With a temporary bean-temperature reference, fit the coefficients and filter lag in settings across the doses, beans and fan ranges intended for use:

```text
predicted = inlet_gain * inlet + exhaust_gain * exhaust + bias
estimate += (predicted - estimate) * dt / (time_constant + dt)
```

The initial coefficients are placeholders. Set `estimate_enabled` to true only after calibration. For each calibrated profile, add a numeric `estimated_end_c` value to its JSON `metadata` object. Without both the enabled model and a profile endpoint, timing stays unchanged.

When enabled, the estimate can end roasting at most 15 seconds early or extend it at most 15 seconds while waiting for the endpoint. Very short profiles use a smaller bound of one quarter of their duration. The end correction never changes the inlet PID target, fan schedule or hard maximum roast duration. Final profile target and fan values hold during an extension. STOP ROAST and E-STOP override it.

### Web debug settings

Open Debug in the navigation bar, or `/debug`, while the on-device app is running. Every value in `roaster_settings.json` is accessible here. The page also shows worker health, sample age, temperatures, relay/fan commands, and saved versus active JSON. Sensor enable, manual CSV recording, stop, reset and E-STOP controls use the same controller as the main dashboard.

Save settings only while idle or fully cooled. Control settings apply immediately for the next roast. GPIO pins, relay polarity, fan PWM frequency and hardware enable are saved but need an app restart. Starting a new roast is blocked until pending output changes are applied or reverted to the active values. Saving does not restart the app or energize outputs. Restart the Python app or its systemd service on the Pi after reviewing pending changes.

Validation keeps the mechanical relay timing limits, the 15-second estimate bound, finite numeric values, valid pin assignments and cooling thresholds. Simultaneous edits from an old browser tab cannot silently overwrite newer saved settings. Reload saved settings discards unsaved form edits. A write failure leaves the previous file and active settings intact.

The simulator saves its settings separately in `data/simulator/roaster_settings.json` and uses that copy on subsequent launches. This lets you test edits without changing physical-device configuration. A standalone Flask process without the controller shows an unavailable message and cannot save settings.

## DOOM shortcut

From the main menu only, press and release Back five times within two seconds.
Turning the knob, selecting anything or leaving the main menu resets the sequence.
DOOM uses the knob to turn, Back to fire and the rotary button to quit to the menu.
Roast starts are blocked while the game is open. E-stop from the web app also exits the game.

The Pi needs the compiled `doom-tft` engine and `doom1.wad` in
`on-device-codebase/DOOM`. System Freedoom at `/usr/share/games/doom/freedoom1.wad`
is also supported. Missing game files show a message instead of closing the app.
The laptop simulator recognizes the shortcut and shows a Pi-only message.

## Deploying the Codebase
The codebase is deployed to the pi using git. The entire codebase is designed to run within a Python virtual environment on device. To install the codebase, clone the github repository to the device, activate the virtual environment in the repository root directory, and then run `app.py`. Look for missing dependencies and install them. Then run `app.py` again after installing all necessary dependencies.

## Wi-Fi Setup

### Phone Wi-Fi setup
The QR button asks the Wi-Fi service to check NetworkManager. When the Pi has a Wi-Fi connection, the TFT shows the dashboard QR code. Otherwise it explains that Wi-Fi is required and opens a password-protected setup network.

Join the network and enter the password shown on the TFT. Keep the phone on that network if it reports no internet, then open http://10.42.0.1. Enter your network name and Wi-Fi password. The setup network disappears while the Pi connects. On success, the TFT shows the dashboard QR code. If the credentials fail, the setup network returns with the same password so you can try again. The helper starts at boot and waits for the QR button. It changes networks when requested. The setup form supports open networks and personal WPA/WPA2 networks, including WPA3 transition mode.

### Install on the Pi

    sudo apt install dnsmasq-base
    sudo install -m 0644 on-device-codebase/deploy/cupstone-wifi.service /etc/systemd/system/cupstone-wifi.service
    sudo systemctl daemon-reload
    sudo systemctl enable --now cupstone-wifi.service
    sudo systemctl restart cupstone.service

NetworkManager uses dnsmasq-base to provide addresses to phones on its shared Wi-Fi connection. The helper manages the network through nmcli and uses Flask to serve only the setup page on the hotspot address at port 80.

The separate helper runs as root so it can manage NetworkManager and store Wi-Fi credentials. The display keeps running under cupstone and sends a fixed request through a local socket. Hotspot and saved-network credentials are stored in root-only files. The display reads setup details from /run/cupstone-wifi/status.json.
