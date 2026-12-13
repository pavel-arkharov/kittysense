# Ticket B-firmware

Scope dir: `firmware/` (touch other dirs only if the ticket says so).
Contract: `docs/CONTRACT.md` — follow exactly; if it is wrong, note it in your PR, do not silently diverge.

## Task
Pico W firmware in C++ with Pico SDK (pico_cyw43_arch_lwip_threadsafe_background + lwIP MQTT app). First: install toolchain on macOS (brew install --cask gcc-arm-embedded or arm-none-eabi-gcc, clone pico-sdk with submodules into ~/pico/pico-sdk, PICO_BOARD=pico_w) and document in firmware/README.md. Design: `ISensor` interface {bool init(); bool read(float& tC, float& pHpa);} with FakeSensor (synthetic curve) and Bmp280Sensor (I2C0, GP4 SDA/GP5 SCL, addr 0x76/0x77, Bosch compensation formulas) selected by CMake option SENSOR=fake|bmp280. Moving average N (config). Wi-Fi + MQTT reconnect with backoff, LWT availability, subscribe led/set → onboard LED (cyw43 GPIO) + led/state, config/set JSON parse (tiny hand parser ok), verbose/compact per contract, echo mode not needed on Pico side beyond publishing. secrets.h.example. Host-buildable unit tests for moving average, payload formatting and BMP280 compensation math (plain CMake + ctest, no hardware). GitHub Actions workflow building the .uf2 for both SENSOR values and running host tests.

## Done when
- Code + README in `firmware/`, tests pass locally, commands documented.
- Branch `feat/b-firmware` pushed, PR opened to `main` with summary, test evidence, and open questions.
- No secrets committed.
