# kittysense firmware (Raspberry Pi Pico W)

C++17 + Pico SDK 2.1.1, `pico_cyw43_arch_lwip_threadsafe_background` + lwIP MQTT.
Implements MQTT contract v1.1 (`docs/CONTRACT.md`), device `bed1`.

## Behaviour
- Samples the sensor every 2 s into a moving average of the last `avg_n` samples (1–32, default 5; changing `avg_n` clears the window).
- Every `interval_s` (default 10) `seq` increments and `kittysense/bed1/state` is published (compact QoS 0, verbose QoS 1). When offline the tick still consumes a `seq`, so drops show up as gaps. `seq` starts at 0 on boot.
- `availability`: LWT `offline` (retained, QoS 1); `online` retained on every connect. Current `led/state` is republished retained on every connect.
- `led/set` (`ON`/`OFF`): callback sets a flag; the main loop drives the onboard LED (cyw43 GPIO) and confirms on `led/state`.
- `config/set` (retained JSON): missing keys keep current values; out-of-range values are ignored. `test` is stored but unused on the Pico (no RTT logging in firmware).
- Wi-Fi/MQTT reconnect with exponential backoff 1 s → 60 s.
- Sensors (build-time `SENSOR`): `fake` (synthetic 23→29 °C curve, 10 min period) or `bmp280` (I2C0, SDA GP4, SCL GP5, address 0x76 then 0x77, Bosch integer compensation).

## Toolchain (macOS)
```sh
brew install cmake
brew install --cask gcc-arm-embedded        # arm-none-eabi-gcc
mkdir -p ~/pico && cd ~/pico
git clone -b 2.1.1 https://github.com/raspberrypi/pico-sdk.git
cd pico-sdk && git submodule update --init   # cyw43-driver, lwip, tinyusb...
export PICO_SDK_PATH=~/pico/pico-sdk          # add to ~/.zshrc
```

## Configure secrets
```sh
cp firmware/secrets.h.example firmware/secrets.h   # gitignored; edit Wi-Fi + broker
```
Without `secrets.h` the build falls back to the placeholder template (used by CI).

## Build
```sh
cd firmware
cmake -S . -B build-fake   -DPICO_BOARD=pico_w -DSENSOR=fake
cmake --build build-fake -j          # -> build-fake/kittysense-fake.uf2
cmake -S . -B build-bmp280 -DPICO_BOARD=pico_w -DSENSOR=bmp280
cmake --build build-bmp280 -j        # -> build-bmp280/kittysense-bmp280.uf2
```

## Flash
Hold BOOTSEL, plug in USB, release; the Pico mounts as `RPI-RP2`:
```sh
cp build-bmp280/kittysense-bmp280.uf2 /Volumes/RPI-RP2/
```
(or `picotool load -x kittysense-bmp280.uf2 -f`). Logs: USB CDC serial, e.g. `screen /dev/tty.usbmodem* 115200`.

## Host unit tests (no hardware, no ARM toolchain)
```sh
cd firmware
cmake -S tests -B build-host && cmake --build build-host && ctest --test-dir build-host --output-on-failure
```
Covers moving average, state payload formatting, config/LED parsing, backoff, and BMP280 compensation (datasheet worked example).

## CI
`.github/workflows/firmware.yml` runs the host tests and builds `.uf2` for `SENSOR=fake` and `SENSOR=bmp280` (artifacts attached to the run).

## Wiring (BMP280)
| BMP280 | Pico W |
|---|---|
| VCC | 3V3 (pin 36) |
| GND | GND (pin 38) |
| SDA | GP4 (pin 6) |
| SCL | GP5 (pin 7) |
| SDO | GND → 0x76, 3V3 → 0x77 |
