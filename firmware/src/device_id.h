// Device identity (contract v1.2, docs/CONTRACT.md "Device identity").
// Include AFTER secrets.h so KS_DEVICE_ID / MQTT_CLIENT_ID from there win.
// KS_DEVICE_ID must be a string literal (e.g. "bed2"); everything below is
// compile-time string-literal concatenation, so no buffers are involved.
#pragma once

#ifndef KS_DEVICE_ID
#define KS_DEVICE_ID "bed1"
#endif

#ifndef KS_TOPIC_ROOT
#define KS_TOPIC_ROOT "kittysense"
#endif

// "<root>/<device>/" (default "kittysense/<device>/")
#define KS_TOPIC_PREFIX KS_TOPIC_ROOT "/" KS_DEVICE_ID "/"

// "kittysense-<device>" unless secrets.h sets an explicit override.
#ifndef MQTT_CLIENT_ID
#define MQTT_CLIENT_ID "kittysense-" KS_DEVICE_ID
#endif

namespace ks {
constexpr const char* kDeviceId = KS_DEVICE_ID;
constexpr const char* kClientId = MQTT_CLIENT_ID;
constexpr const char* kTopicState = KS_TOPIC_PREFIX "state";
constexpr const char* kTopicAvail = KS_TOPIC_PREFIX "availability";  // LWT
constexpr const char* kTopicLedSet = KS_TOPIC_PREFIX "led/set";
constexpr const char* kTopicLedState = KS_TOPIC_PREFIX "led/state";
constexpr const char* kTopicConfigSet = KS_TOPIC_PREFIX "config/set";
}  // namespace ks
