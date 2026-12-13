// Contract v1 payload formatting/parsing (docs/CONTRACT.md). Host-testable.
#pragma once

#include <cstddef>
#include <cstdint>

namespace ks {

enum class Mode { Compact, Verbose };

struct Config {
    int interval_s = 10;   // 1..3600
    Mode mode = Mode::Compact;
    bool test = false;     // only HA/tools act on it; firmware just stores it
    int avg_n = 5;         // 1..32
};

struct Reading {
    uint32_t seq = 0;
    float t = 0;            // moving average, degC
    const float* raw = nullptr;
    size_t raw_n = 0;
    float p = 0;            // hPa
    int32_t rssi = 0;       // dBm
    uint32_t up = 0;        // ms since boot
};

// Writes the state JSON. Returns length, or -1 if buf is too small.
int format_state(char* buf, size_t cap, const Reading& r, Mode mode);

// Applies a config/set JSON payload onto cfg. Missing keys keep current
// values; invalid values for a key are ignored. Returns true if at least one
// key was applied. `json` need not be NUL-terminated.
bool parse_config(const char* json, size_t len, Config& cfg);

// Parses "ON"/"OFF" (case-insensitive, surrounding whitespace ok).
// Returns 1 for ON, 0 for OFF, -1 otherwise.
int parse_onoff(const char* s, size_t len);

// Reconnect backoff: base * 2^attempt, capped at max_ms.
uint32_t backoff_ms(uint32_t attempt, uint32_t base_ms = 1000, uint32_t max_ms = 60000);

}  // namespace ks
