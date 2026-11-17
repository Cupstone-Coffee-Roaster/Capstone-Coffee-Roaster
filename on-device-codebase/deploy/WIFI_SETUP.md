# Phone Wi-Fi setup

The QR button asks the Wi-Fi service to check NetworkManager. When the Pi has a Wi-Fi connection, the TFT shows the dashboard QR code. Otherwise it explains that Wi-Fi is required and opens a password-protected setup network.

Join the network and enter the password shown on the TFT. Keep the phone on that network if it reports no internet, then open http://10.42.0.1. Enter your network name and Wi-Fi password. The setup network disappears while the Pi connects. On success, the TFT shows the dashboard QR code. If the credentials fail, the setup network returns with the same password so you can try again.

The helper starts at boot and waits for the QR button. It changes networks when requested. Back returns to the menu while an active setup network remains available.

## Install on the Pi

These instructions use the existing checkout at /home/cupstone/repo/Capstone-Coffee-Roaster, the cupstone account, wlan0, Raspberry Pi OS Bookworm or later, and NetworkManager.

Sync the updated app.py, wifi_setup.py, wifi_setup.html, and deployment files to the Pi. Flask must be installed in the project's existing virtual environment.

    cd /home/cupstone/repo/Capstone-Coffee-Roaster
    sudo apt install dnsmasq-base
    sudo install -m 0644 on-device-codebase/deploy/cupstone-wifi.service /etc/systemd/system/cupstone-wifi.service
    sudo systemctl daemon-reload
    sudo systemctl enable --now cupstone-wifi.service
    sudo systemctl restart cupstone.service

NetworkManager uses dnsmasq-base to provide addresses to phones on its shared Wi-Fi connection. The helper manages the network through nmcli and uses Flask to serve only the setup page on the hotspot address at port 80. The normal dashboard continues to run in app.py.

The separate helper runs as root so it can manage NetworkManager and store Wi-Fi credentials. The display keeps running under cupstone and sends a fixed request through a local socket. Hotspot and saved-network credentials are stored in root-only files. The display reads setup details from /run/cupstone-wifi/status.json.

If the interface or user differs, edit CUPSTONE_WIFI_INTERFACE and add CUPSTONE_WIFI_GROUP in the service file. Adjust the checkout and Python paths there as needed.

## Verify

1. With working Wi-Fi, select the QR button and check that the dashboard QR appears.
2. Temporarily turn off the Wi-Fi network the Pi uses. Select the QR button again and check the setup name, password, and local URL.
3. Join from a phone and submit incorrect credentials. The setup network should return.
4. Rejoin and submit correct credentials. The TFT should show the dashboard QR and the saved connection should reconnect after reboot.

The setup form supports open networks and personal WPA/WPA2 networks, including WPA3 transition mode. Enterprise networks, captive-portal sign-in, and WPA3-only networks require separate support. Enter a hidden network's exact name in the same form.

Connection status checks Wi-Fi association and address configuration. Cloudflare Tunnel still needs internet access after Wi-Fi connects. The setup page works locally without Cloudflare or internet access.

    sudo journalctl -u cupstone-wifi.service -b -n 60 --no-pager

To stop the helper and its setup network:

    sudo systemctl disable --now cupstone-wifi.service
    sudo nmcli connection down uuid 92591845-c7ef-4853-a031-a4dd94b42fd1

The final command is only needed while the setup network is active.
