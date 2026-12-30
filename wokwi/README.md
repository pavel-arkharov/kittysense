# wokwi/ — Pico W + BMP280 Web Simulator

Runs the **actual C++ Pico W firmware** (`firmware/`, `SENSOR=bmp280`) in the **free** Wokwi browser simulator while keeping all simulation strictly on your local machine — **nothing from `wokwi/` or `simulator/` ever needs to be deployed to prod servers**.

Every server component is decoupled via the MQTT contract (`docs/CONTRACT.md`):
- **Local machine:** Wokwi browser tab (+ optional local-only bridge container if prod MQTT isn't publicly exposed)
- **Live stack:** MQTT broker (Mosquitto) → Home Assistant (`ha/packages/`) → Grafana Cloud (`grafana/cloud/README.md`, including `kittysense_cloud.json` and `kittysense_home.json`)

## Files

| file | role |
|---|---|
| `secrets.h.example` | Template for Wokwi firmware build (`wokwi/secrets.h` is gitignored) |
| `Dockerfile.builder`, `build-firmware.sh` | Builds `firmware/` (`SENSOR=bmp280`) in Docker → `wokwi/build/kittysense-bmp280.uf2` |
| `diagram.json` | Raspberry Pi Pico W (`board-pi-pico-w`) wired to BMP280 (GP4/GP5/3V3/GND) + UART Serial Monitor |
| `bmp280.chip.json`, `bmp280.chip.c` | Custom I2C BMP280 chip (`0x76`, chip ID `0x58`) with live Temperature (°C) & Pressure (hPa) sliders |
| `common.sh` | Shared defaults (`DEFAULT_DEMO_PREFIX`, bridge stanza, C string escaping) |
| `bridge.sh` | Local-only Mosquitto bridge (`Wokwi -> private/remote prod MQTT broker`, nothing on prod) |

---

## Choose your deployment topology

### Mode A — Remote / prod servers, public prod MQTT broker (zero local containers)

```text
[Local browser: Wokwi .uf2] ──► [Prod MQTT] ──► [Prod HA] ──► [Grafana Cloud]
```

Build the `.uf2` pointing directly at your prod MQTT broker (credentials stay in gitignored `wokwi/build/gen_secrets.h`):

```sh
MQTT_HOST=mqtt.prod.example.com MQTT_PORT=1883 \
MQTT_USER=kittysense MQTT_PASS=secret \
KS_DEVICE_ID=bed1 KS_TOPIC_ROOT=kittysense \
make wokwi-build
```

No containers need to run locally, and nothing simulator-related touches prod.

### Mode B — Remote / prod servers, private prod MQTT broker (LAN / VPN / Tailscale)

```text
[Local browser: Wokwi .uf2] ─► test.mosquitto.org ─► [Local-only bridge] ─► [Private Prod MQTT] ─► [Prod HA] ─► [Grafana Cloud]
```

1. Build the `.uf2` with default relay settings (`test.mosquitto.org` + `DEMO_PREFIX`):
   ```sh
   make wokwi-build
   ```
2. Start the **local-only** bridge on your laptop (reads `MQTT_HOST/PORT/USER/PASS` from `.env` or explicit `TARGET_MQTT_*`):
   ```sh
   TARGET_MQTT_HOST=192.168.1.50 TARGET_MQTT_PORT=1883 \
   TARGET_MQTT_USER=kittysense TARGET_MQTT_PASS=secret \
   make wokwi-bridge
   ```
3. Stop it after the demo with `make wokwi-bridge-down`. Nothing is installed or exposed on the prod server.

---

## Load into Wokwi Web Simulator (same for both modes)

1. Open **[wokwi.com/projects/new/pi-pico-w-sdk](https://wokwi.com/projects/new/pi-pico-w-sdk)**.
2. Click the blue **`+`** button on the diagram canvas → **Custom Chip** → name **`bmp280`** (language **C**) → **Create**.
   - Paste [`wokwi/bmp280.chip.json`](bmp280.chip.json) and [`wokwi/bmp280.chip.c`](bmp280.chip.c).
3. Paste [`wokwi/diagram.json`](diagram.json) into `diagram.json`.
4. Click **Save** on Wokwi so the circuit is bookmarked.
5. Click inside the code editor, press **`F1`** → **"Upload Firmware and Start Simulation…"** → select `wokwi/build/kittysense-bmp280.uf2`.

## Live presentation

1. Put the **Wokwi tab** and the **Grafana Cloud dashboard** (`kittysense-home` or `kittysense-cloud`) side by side.
2. Click the **BMP280** chip in Wokwi and drag **Temperature (°C)** above **`27.0 °C`**:
   - Grafana temperature rises past `T_on`.
   - After HA's `hold_on_s`, Occupancy turns **`occupied`** and the **Pico W green onboard LED turns ON**.
3. Drag **Temperature (°C)** below **`25.5 °C`**:
   - After `hold_off_s`, Occupancy returns to **`vacant`** and the **Pico W LED turns OFF**.
