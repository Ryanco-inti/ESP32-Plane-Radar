#/bin/bash

python3 -m esptool --chip esp32c3 --port /dev/cu.usbmodem101 write_flash 0x0 /Users/ryancolwell/projects/ESP32-Plane-Radar/release/plane-radar-merged.bin
