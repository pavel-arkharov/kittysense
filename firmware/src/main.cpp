// kittysense Pico W firmware — contract v1.2 (docs/CONTRACT.md).
//
// Main loop (single thread; lwIP runs in the background IRQ context via
// pico_cyw43_arch_lwip_threadsafe_background, so every lwIP call below is
// wrapped in cyw43_arch_lwip_begin/end):
//   - every 2 s:          read sensor, push into moving average
//   - every interval_s:   seq++, publish state (skipped when offline -> gap)
//   - always:             apply pending led/set and config/set, keep
//                         Wi-Fi + MQTT up with exponential backoff 1 s..60 s.
#include <cstdio>
#include <cstring>

#include "lwip/apps/mqtt.h"
#include "lwip/dns.h"
#include "lwip/ip_addr.h"
#include "moving_average.h"
#include "payload.h"
#include "pico/cyw43_arch.h"
#include "pico/stdlib.h"
#include "secrets.h"
#include "device_id.h"  // after secrets.h: KS_DEVICE_ID -> topics, client id
#include "sensor.h"

#ifndef KS_MQTT_PORT
#define KS_MQTT_PORT 1883
#endif
#ifndef MQTT_USER
#define MQTT_USER nullptr
#endif
#ifndef MQTT_PASS
#define MQTT_PASS nullptr
#endif

namespace {

using ks::kTopicAvail;
using ks::kTopicConfigSet;
using ks::kTopicLedSet;
using ks::kTopicLedState;
using ks::kTopicState;
constexpr uint32_t kSamplePeriodMs = 2000;

enum class InTopic { None, LedSet, ConfigSet };

// ---- shared between lwIP callbacks and main loop ----
volatile bool g_mqtt_connected = false;
volatile bool g_mqtt_connecting = false;
volatile bool g_just_connected = false;
volatile int g_led_request = -1;  // -1 none, 0 OFF, 1 ON
volatile bool g_config_pending = false;
char g_config_buf[256];
volatile size_t g_config_len = 0;

InTopic g_in_topic = InTopic::None;
char g_in_buf[256];
size_t g_in_len = 0;
bool g_in_overflow = false;

mqtt_client_t* g_client = nullptr;
volatile bool g_dns_done = false;
ip_addr_t g_broker_ip;
volatile bool g_dns_ok = false;

// ---- lwIP callbacks (run with lwIP lock held) ----
void on_incoming_publish(void*, const char* topic, u32_t) {
    g_in_len = 0;
    g_in_overflow = false;
    if (std::strcmp(topic, kTopicLedSet) == 0) g_in_topic = InTopic::LedSet;
    else if (std::strcmp(topic, kTopicConfigSet) == 0) g_in_topic = InTopic::ConfigSet;
    else g_in_topic = InTopic::None;
}

void on_incoming_data(void*, const u8_t* data, u16_t len, u8_t flags) {
    if (g_in_topic == InTopic::None) return;
    if (g_in_len + len > sizeof(g_in_buf)) g_in_overflow = true;
    else { std::memcpy(g_in_buf + g_in_len, data, len); g_in_len += len; }
    if (!(flags & MQTT_DATA_FLAG_LAST) || g_in_overflow) return;
    if (g_in_topic == InTopic::LedSet) {
        int v = ks::parse_onoff(g_in_buf, g_in_len);
        if (v >= 0) g_led_request = v;  // applied by main loop
    } else {
        std::memcpy(g_config_buf, g_in_buf, g_in_len);
        g_config_len = g_in_len;
        g_config_pending = true;
    }
    g_in_topic = InTopic::None;
}

void on_connection(mqtt_client_t*, void*, mqtt_connection_status_t status) {
    g_mqtt_connecting = false;
    if (status == MQTT_CONNECT_ACCEPTED) {
        g_mqtt_connected = true;
        g_just_connected = true;
    } else {
        g_mqtt_connected = false;
    }
}

void on_dns(const char*, const ip_addr_t* ip, void*) {
    g_dns_ok = ip != nullptr;
    if (ip) g_broker_ip = *ip;
    g_dns_done = true;
}

// ---- helpers (main loop) ----
void publish(const char* topic, const char* payload, uint8_t qos, bool retain) {
    cyw43_arch_lwip_begin();
    if (g_client && mqtt_client_is_connected(g_client))
        mqtt_publish(g_client, topic, payload, static_cast<u16_t>(std::strlen(payload)), qos,
                     retain ? 1 : 0, nullptr, nullptr);
    cyw43_arch_lwip_end();
}

bool resolve_broker() {
    if (ipaddr_aton(MQTT_HOST, &g_broker_ip)) return true;
    g_dns_done = false;
    cyw43_arch_lwip_begin();
    err_t err = dns_gethostbyname(MQTT_HOST, &g_broker_ip, on_dns, nullptr);
    cyw43_arch_lwip_end();
    if (err == ERR_OK) return true;
    if (err != ERR_INPROGRESS) return false;
    absolute_time_t until = make_timeout_time_ms(5000);
    while (!g_dns_done && !time_reached(until)) sleep_ms(10);
    return g_dns_done && g_dns_ok;
}

bool start_mqtt_connect() {
    if (!resolve_broker()) return false;
    static mqtt_connect_client_info_t ci;
    std::memset(&ci, 0, sizeof ci);
    ci.client_id = ks::kClientId;
    ci.client_user = MQTT_USER;
    ci.client_pass = MQTT_PASS;
    ci.keep_alive = 30;
    ci.will_topic = kTopicAvail;
    ci.will_msg = "offline";
    ci.will_qos = 1;
    ci.will_retain = 1;
    cyw43_arch_lwip_begin();
    if (!g_client) {
        g_client = mqtt_client_new();
        if (g_client) mqtt_set_inpub_callback(g_client, on_incoming_publish, on_incoming_data, nullptr);
    } else {
        mqtt_disconnect(g_client);  // ensure clean state
    }
    err_t err = g_client ? mqtt_client_connect(g_client, &g_broker_ip, KS_MQTT_PORT, on_connection, nullptr, &ci)
                         : ERR_MEM;
    cyw43_arch_lwip_end();
    g_mqtt_connecting = (err == ERR_OK);
    return g_mqtt_connecting;
}

void on_mqtt_connected(bool led_on) {
    publish(kTopicAvail, "online", 1, true);
    publish(kTopicLedState, led_on ? "ON" : "OFF", 1, true);
    cyw43_arch_lwip_begin();
    mqtt_subscribe(g_client, kTopicLedSet, 1, nullptr, nullptr);
    mqtt_subscribe(g_client, kTopicConfigSet, 1, nullptr, nullptr);
    cyw43_arch_lwip_end();
}

bool wifi_up() {
    return cyw43_tcpip_link_status(&cyw43_state, CYW43_ITF_STA) == CYW43_LINK_UP;
}

}  // namespace

int main() {
    stdio_init_all();
    if (cyw43_arch_init()) { printf("cyw43 init failed\n"); return 1; }
    cyw43_arch_enable_sta_mode();

    ks::ISensor& sensor = ks::make_sensor();
    bool sensor_ok = sensor.init();
    printf("sensor init: %s\n", sensor_ok ? "ok" : "FAILED (will retry)");
    printf("device: %s, mqtt client id: %s\n", ks::kDeviceId, ks::kClientId);

    ks::Config cfg;
    ks::MovingAverage avg(static_cast<size_t>(cfg.avg_n));
    bool led_on = false;
    cyw43_arch_gpio_put(CYW43_WL_GPIO_LED_PIN, 0);

    uint32_t seq = 0;
    bool first_publish = true;
    float last_p = 0;
    absolute_time_t next_sample = get_absolute_time();
    absolute_time_t next_publish = make_timeout_time_ms(static_cast<uint32_t>(cfg.interval_s) * 1000);
    absolute_time_t next_retry = get_absolute_time();
    uint32_t attempt = 0;

    for (;;) {
        // --- connectivity with backoff ---
        if (!g_mqtt_connected && !g_mqtt_connecting && time_reached(next_retry)) {
            bool ok;
            if (!wifi_up()) {
                printf("wifi connect...\n");
                uint32_t auth = WIFI_PASSWORD[0] ? CYW43_AUTH_WPA2_AES_PSK : CYW43_AUTH_OPEN;
                ok = cyw43_arch_wifi_connect_timeout_ms(WIFI_SSID, WIFI_PASSWORD, auth, 15000) == 0;
                if (ok) ok = start_mqtt_connect();
            } else {
                printf("mqtt connect...\n");
                ok = start_mqtt_connect();
            }
            uint32_t wait = ks::backoff_ms(attempt);
            if (attempt < 16) ++attempt;
            next_retry = make_timeout_time_ms(wait);
            if (!ok) printf("connect failed, retry in %lu ms\n", static_cast<unsigned long>(wait));
        }
        if (g_just_connected) {
            g_just_connected = false;
            attempt = 0;
            printf("mqtt connected\n");
            on_mqtt_connected(led_on);
        }
        if (g_mqtt_connected && !wifi_up()) g_mqtt_connected = false;

        // --- pending commands from broker ---
        int req = g_led_request;
        if (req >= 0) {
            g_led_request = -1;
            led_on = req == 1;
            cyw43_arch_gpio_put(CYW43_WL_GPIO_LED_PIN, led_on ? 1 : 0);
            publish(kTopicLedState, led_on ? "ON" : "OFF", 1, true);
            printf("led: %s\n", led_on ? "ON" : "OFF");
        }
        if (g_config_pending) {
            char buf[sizeof g_config_buf];
            cyw43_arch_lwip_begin();  // callbacks run under the lwIP lock
            size_t n = g_config_len;
            std::memcpy(buf, g_config_buf, n);
            g_config_pending = false;
            cyw43_arch_lwip_end();
            int old_n = cfg.avg_n, old_i = cfg.interval_s;
            if (ks::parse_config(buf, n, cfg)) {
                if (cfg.avg_n != old_n) avg.setWindow(static_cast<size_t>(cfg.avg_n));
                if (cfg.interval_s != old_i)
                    next_publish = make_timeout_time_ms(static_cast<uint32_t>(cfg.interval_s) * 1000);
                printf("config: interval=%d mode=%s avg_n=%d test=%d\n", cfg.interval_s,
                       cfg.mode == ks::Mode::Verbose ? "verbose" : "compact", cfg.avg_n, cfg.test);
            }
        }

        // --- sampling ---
        if (time_reached(next_sample)) {
            next_sample = delayed_by_ms(next_sample, kSamplePeriodMs);
            float t, p;
            if (sensor.read(t, p)) { avg.add(t); last_p = p; }
        }

        // --- publishing ---
        if (time_reached(next_publish)) {
            next_publish = delayed_by_ms(next_publish, static_cast<uint32_t>(cfg.interval_s) * 1000);
            if (time_reached(next_publish))  // fell far behind: resync
                next_publish = make_timeout_time_ms(static_cast<uint32_t>(cfg.interval_s) * 1000);
            if (!avg.empty()) {
                uint32_t this_seq = first_publish ? 0 : seq + 1;
                first_publish = false;
                seq = this_seq;
                if (g_mqtt_connected) {
                    float raw[ks::MovingAverage::kMaxN];
                    ks::Reading r;
                    r.seq = seq;
                    r.t = avg.average();
                    r.raw = raw;
                    r.raw_n = avg.samples(raw, ks::MovingAverage::kMaxN);
                    r.p = last_p;
                    int32_t rssi = 0;
                    cyw43_wifi_get_rssi(&cyw43_state, &rssi);
                    r.rssi = rssi;
                    r.up = to_ms_since_boot(get_absolute_time());
                    char out[512];
                    if (ks::format_state(out, sizeof out, r, cfg.mode) > 0) {
                        publish(kTopicState, out, cfg.mode == ks::Mode::Verbose ? 1 : 0, false);
                        printf("[seq=%lu] %s\n", static_cast<unsigned long>(seq), out);
                    }
                }
            }
        }
        sleep_ms(10);
    }
}
