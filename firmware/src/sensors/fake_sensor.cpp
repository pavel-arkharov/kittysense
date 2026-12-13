// Synthetic curve: ~23 degC baseline, slow rise to ~29 degC ("cat on bed")
// and back, with small deterministic noise. Period 10 minutes.
#include <cmath>

#include "pico/time.h"
#include "sensor.h"

namespace ks {
namespace {

class FakeSensor : public ISensor {
public:
    bool init() override { return true; }
    bool read(float& tC, float& pHpa) override {
        float s = static_cast<float>(to_ms_since_boot(get_absolute_time())) / 1000.0f;
        float phase = std::fmod(s, 600.0f) / 600.0f;  // 0..1
        float bump = 0.5f - 0.5f * std::cos(phase * 2.0f * 3.14159265f);
        seed_ = seed_ * 1103515245u + 12345u;
        float noise = (static_cast<float>((seed_ >> 16) & 0xFF) / 255.0f - 0.5f) * 0.1f;
        tC = 23.0f + 6.0f * bump + noise;
        pHpa = 1008.0f + noise;
        return true;
    }
private:
    unsigned seed_ = 1;
};

}  // namespace

ISensor& make_sensor() {
    static FakeSensor s;
    return s;
}

}  // namespace ks
