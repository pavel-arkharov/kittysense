// BMP280 on I2C0 (GP4 SDA, GP5 SCL). Probes 0x76 then 0x77.
#include "bmp280_compensation.h"
#include "hardware/gpio.h"
#include "hardware/i2c.h"
#include "sensor.h"

namespace ks {
namespace {

constexpr uint kSda = 4, kScl = 5;
constexpr uint8_t kRegId = 0xD0, kRegCtrlMeas = 0xF4, kRegConfig = 0xF5,
                  kRegCalib = 0x88, kRegData = 0xF7, kChipId = 0x58;

class Bmp280Sensor : public ISensor {
public:
    bool init() override {
        i2c_init(i2c0, 100 * 1000);
        gpio_set_function(kSda, GPIO_FUNC_I2C);
        gpio_set_function(kScl, GPIO_FUNC_I2C);
        gpio_pull_up(kSda);
        gpio_pull_up(kScl);
        const uint8_t addrs[] = {0x76, 0x77};
        for (uint8_t a : addrs) {
            uint8_t id = 0;
            addr_ = a;
            if (readRegs(kRegId, &id, 1) && id == kChipId) { found_ = true; break; }
        }
        if (!found_) return false;
        uint8_t raw[24];
        if (!readRegs(kRegCalib, raw, sizeof raw)) return false;
        calib_ = bmp280_parse_calib(raw);
        // config: t_sb=1000ms, filter x4; ctrl_meas: osrs_t x2, osrs_p x16, normal mode
        return writeReg(kRegConfig, (0b101 << 5) | (0b010 << 2)) &&
               writeReg(kRegCtrlMeas, (0b010 << 5) | (0b101 << 2) | 0b11);
    }
    bool read(float& tC, float& pHpa) override {
        if (!found_ && !init()) return false;
        uint8_t raw[6];
        if (!readRegs(kRegData, raw, sizeof raw)) return false;
        int32_t adcT, adcP;
        bmp280_parse_adc(raw, adcT, adcP);
        if (adcT == 0x80000) return false;  // measurement skipped / not ready
        bmp280_compensate(adcT, adcP, calib_, tC, pHpa);
        return true;
    }
private:
    bool readRegs(uint8_t reg, uint8_t* dst, size_t n) {
        if (i2c_write_blocking_until(i2c0, addr_, &reg, 1, true, make_timeout_time_ms(50)) != 1) return false;
        return i2c_read_blocking_until(i2c0, addr_, dst, n, false, make_timeout_time_ms(50)) == int(n);
    }
    bool writeReg(uint8_t reg, uint8_t v) {
        uint8_t b[2] = {reg, v};
        return i2c_write_blocking_until(i2c0, addr_, b, 2, false, make_timeout_time_ms(50)) == 2;
    }
    uint8_t addr_ = 0x76;
    bool found_ = false;
    Bmp280Calib calib_{};
};

}  // namespace

ISensor& make_sensor() {
    static Bmp280Sensor s;
    return s;
}

}  // namespace ks
