#include "check.h"
#include "payload.h"
using namespace ks;
static bool cfg(const char* s, Config& c) { return parse_config(s, std::strlen(s), c); }
int main() {
    char buf[256];
    Reading r; r.seq = 1234; r.t = 24.374f;
    CHECK(format_state(buf, sizeof buf, r, Mode::Compact) > 0);
    CHECK_STR(buf, "{\"seq\":1234,\"t\":24.37}");
    float raw[] = {24.31f, 24.40f, 24.39f, 24.38f, 24.37f};
    r.raw = raw; r.raw_n = 5; r.p = 1008.424f; r.rssi = -61; r.up = 3605123;
    CHECK(format_state(buf, sizeof buf, r, Mode::Verbose) > 0);
    CHECK_STR(buf, "{\"seq\":1234,\"t\":24.37,\"raw\":[24.31,24.40,24.39,24.38,24.37],\"p\":1008.42,\"rssi\":-61,\"up\":3605123}");
    r.t = -0.004f; r.seq = 0;
    format_state(buf, sizeof buf, r, Mode::Compact);
    CHECK_STR(buf, "{\"seq\":0,\"t\":0.00}");
    r.t = -3.456f;
    format_state(buf, sizeof buf, r, Mode::Compact);
    CHECK_STR(buf, "{\"seq\":0,\"t\":-3.46}");
    CHECK(format_state(buf, 10, r, Mode::Compact) == -1);
    r.seq = 4294967295u; r.t = 1;
    format_state(buf, sizeof buf, r, Mode::Compact);
    CHECK_STR(buf, "{\"seq\":4294967295,\"t\":1.00}");

    Config c;
    CHECK(cfg("{\"interval_s\": 1, \"mode\": \"verbose\", \"test\": true, \"avg_n\": 8}", c));
    CHECK(c.interval_s == 1 && c.mode == Mode::Verbose && c.test && c.avg_n == 8);
    CHECK(cfg("{\"mode\":\"compact\"}", c));  // missing keys keep values
    CHECK(c.interval_s == 1 && c.mode == Mode::Compact && c.test && c.avg_n == 8);
    CHECK(!cfg("{\"interval_s\": 0, \"avg_n\": 33}", c));  // out of range ignored
    CHECK(c.interval_s == 1 && c.avg_n == 8);
    CHECK(!cfg("{\"interval_s\": 2.5}", c));
    CHECK(cfg("{\"interval_s\":3600,\"test\":false}", c));
    CHECK(c.interval_s == 3600 && !c.test);
    CHECK(!cfg("garbage", c));
    CHECK(!cfg("", c));
    // not NUL-terminated
    const char nt[] = {'{', '"', 'a', 'v', 'g', '_', 'n', '"', ':', '4', '}', 'X', '9'};
    CHECK(parse_config(nt, 11, c) && c.avg_n == 4);

    CHECK(parse_onoff("ON", 2) == 1);
    CHECK(parse_onoff(" off\n", 5) == 0);
    CHECK(parse_onoff("on", 2) == 1);
    CHECK(parse_onoff("1", 1) == -1);
    CHECK(parse_onoff("ONX", 3) == -1);

    CHECK(backoff_ms(0) == 1000);
    CHECK(backoff_ms(1) == 2000);
    CHECK(backoff_ms(5) == 32000);
    CHECK(backoff_ms(6) == 60000);
    CHECK(backoff_ms(1000) == 60000);
    DONE();
}
