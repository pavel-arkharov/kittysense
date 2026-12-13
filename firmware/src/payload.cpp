#include "payload.h"

#include <cctype>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace ks {

namespace {

// Appends printf-formatted text; tracks overflow.
struct Out {
    char* buf; size_t cap; size_t len = 0; bool ok = true;
    void put(const char* fmt, ...) __attribute__((format(printf, 2, 3)));
};

void Out::put(const char* fmt, ...) {
    if (!ok) return;
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf + len, cap - len, fmt, ap);
    va_end(ap);
    if (n < 0 || static_cast<size_t>(n) >= cap - len) { ok = false; return; }
    len += static_cast<size_t>(n);
}

// Formats v with 2 decimals without relying on printf float support quirks
// (and avoids "-0.00").
void put_fixed2(Out& o, float v) {
    long scaled = static_cast<long>(v >= 0 ? v * 100.0f + 0.5f : v * 100.0f - 0.5f);
    bool neg = scaled < 0;
    unsigned long a = static_cast<unsigned long>(neg ? -scaled : scaled);
    o.put("%s%lu.%02lu", neg ? "-" : "", a / 100, a % 100);
}

const char* skip_ws(const char* p, const char* e) {
    while (p < e && std::isspace(static_cast<unsigned char>(*p))) ++p;
    return p;
}

// Finds the value start for "key" at top level of a flat JSON object.
const char* find_key(const char* s, const char* e, const char* key) {
    size_t kl = std::strlen(key);
    for (const char* p = s; p + kl + 2 <= e; ++p) {
        if (*p == '"' && std::strncmp(p + 1, key, kl) == 0 && p[kl + 1] == '"') {
            const char* q = skip_ws(p + kl + 2, e);
            if (q < e && *q == ':') return skip_ws(q + 1, e);
        }
    }
    return nullptr;
}

bool parse_int(const char* p, const char* e, long& out) {
    if (!p || p >= e) return false;
    char tmp[16]; size_t n = 0;
    while (p < e && n < sizeof(tmp) - 1 && (std::isdigit(static_cast<unsigned char>(*p)) || *p == '-' || *p == '+'))
        tmp[n++] = *p++;
    if (n == 0) return false;
    if (p < e && (*p == '.' || *p == 'e' || *p == 'E')) return false;  // non-integer
    tmp[n] = 0;
    char* end = nullptr;
    out = std::strtol(tmp, &end, 10);
    return end && *end == 0;
}

bool match_lit(const char* p, const char* e, const char* lit) {
    size_t l = std::strlen(lit);
    return p && static_cast<size_t>(e - p) >= l && std::strncmp(p, lit, l) == 0;
}

}  // namespace

int format_state(char* buf, size_t cap, const Reading& r, Mode mode) {
    if (!buf || cap == 0) return -1;
    Out o{buf, cap};
    o.put("{\"seq\":%lu,\"t\":", static_cast<unsigned long>(r.seq));
    put_fixed2(o, r.t);
    if (mode == Mode::Verbose) {
        o.put(",\"raw\":[");
        for (size_t i = 0; i < r.raw_n; ++i) {
            if (i) o.put(",");
            put_fixed2(o, r.raw[i]);
        }
        o.put("],\"p\":");
        put_fixed2(o, r.p);
        o.put(",\"rssi\":%ld,\"up\":%lu", static_cast<long>(r.rssi), static_cast<unsigned long>(r.up));
    }
    o.put("}");
    return o.ok ? static_cast<int>(o.len) : -1;
}

bool parse_config(const char* json, size_t len, Config& cfg) {
    if (!json) return false;
    const char* e = json + len;
    bool any = false;
    long v;
    if (parse_int(find_key(json, e, "interval_s"), e, v) && v >= 1 && v <= 3600) {
        cfg.interval_s = static_cast<int>(v); any = true;
    }
    if (parse_int(find_key(json, e, "avg_n"), e, v) && v >= 1 && v <= 32) {
        cfg.avg_n = static_cast<int>(v); any = true;
    }
    if (const char* p = find_key(json, e, "mode")) {
        if (match_lit(p, e, "\"compact\"")) { cfg.mode = Mode::Compact; any = true; }
        else if (match_lit(p, e, "\"verbose\"")) { cfg.mode = Mode::Verbose; any = true; }
    }
    if (const char* p = find_key(json, e, "test")) {
        if (match_lit(p, e, "true")) { cfg.test = true; any = true; }
        else if (match_lit(p, e, "false")) { cfg.test = false; any = true; }
    }
    return any;
}

int parse_onoff(const char* s, size_t len) {
    if (!s) return -1;
    const char* e = s + len;
    s = skip_ws(s, e);
    while (e > s && std::isspace(static_cast<unsigned char>(e[-1]))) --e;
    size_t n = static_cast<size_t>(e - s);
    auto ieq = [&](const char* w) {
        if (std::strlen(w) != n) return false;
        for (size_t i = 0; i < n; ++i)
            if (std::toupper(static_cast<unsigned char>(s[i])) != w[i]) return false;
        return true;
    };
    if (ieq("ON")) return 1;
    if (ieq("OFF")) return 0;
    return -1;
}

uint32_t backoff_ms(uint32_t attempt, uint32_t base_ms, uint32_t max_ms) {
    uint64_t v = base_ms;
    for (uint32_t i = 0; i < attempt && v < max_ms; ++i) v *= 2;
    return v > max_ms ? max_ms : static_cast<uint32_t>(v);
}

}  // namespace ks
