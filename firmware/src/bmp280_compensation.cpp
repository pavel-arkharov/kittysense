#include "bmp280_compensation.h"

namespace ks {

static uint16_t u16le(const uint8_t* p) { return static_cast<uint16_t>(p[0] | (p[1] << 8)); }
static int16_t s16le(const uint8_t* p) { return static_cast<int16_t>(u16le(p)); }

Bmp280Calib bmp280_parse_calib(const uint8_t r[24]) {
    Bmp280Calib c;
    c.dig_T1 = u16le(r + 0);  c.dig_T2 = s16le(r + 2);  c.dig_T3 = s16le(r + 4);
    c.dig_P1 = u16le(r + 6);  c.dig_P2 = s16le(r + 8);  c.dig_P3 = s16le(r + 10);
    c.dig_P4 = s16le(r + 12); c.dig_P5 = s16le(r + 14); c.dig_P6 = s16le(r + 16);
    c.dig_P7 = s16le(r + 18); c.dig_P8 = s16le(r + 20); c.dig_P9 = s16le(r + 22);
    return c;
}

void bmp280_parse_adc(const uint8_t r[6], int32_t& adc_T, int32_t& adc_P) {
    adc_P = (static_cast<int32_t>(r[0]) << 12) | (static_cast<int32_t>(r[1]) << 4) | (r[2] >> 4);
    adc_T = (static_cast<int32_t>(r[3]) << 12) | (static_cast<int32_t>(r[4]) << 4) | (r[5] >> 4);
}

int32_t bmp280_compensate_T(int32_t adc_T, const Bmp280Calib& c, int32_t& t_fine) {
    int32_t var1 = ((((adc_T >> 3) - (static_cast<int32_t>(c.dig_T1) << 1))) *
                    static_cast<int32_t>(c.dig_T2)) >> 11;
    int32_t d = (adc_T >> 4) - static_cast<int32_t>(c.dig_T1);
    int32_t var2 = (((d * d) >> 12) * static_cast<int32_t>(c.dig_T3)) >> 14;
    t_fine = var1 + var2;
    return (t_fine * 5 + 128) >> 8;
}

uint32_t bmp280_compensate_P(int32_t adc_P, const Bmp280Calib& c, int32_t t_fine) {
    int64_t var1 = static_cast<int64_t>(t_fine) - 128000;
    int64_t var2 = var1 * var1 * static_cast<int64_t>(c.dig_P6);
    var2 = var2 + ((var1 * static_cast<int64_t>(c.dig_P5)) * 131072);
    var2 = var2 + (static_cast<int64_t>(c.dig_P4) * 34359738368LL);
    var1 = ((var1 * var1 * static_cast<int64_t>(c.dig_P3)) >> 8) +
           ((var1 * static_cast<int64_t>(c.dig_P2)) * 4096);
    var1 = (((static_cast<int64_t>(1) << 47) + var1) * static_cast<int64_t>(c.dig_P1)) >> 33;
    if (var1 == 0) return 0;  // avoid division by zero
    int64_t p = 1048576 - adc_P;
    p = (((p * 2147483648LL) - var2) * 3125) / var1;
    var1 = (static_cast<int64_t>(c.dig_P9) * (p >> 13) * (p >> 13)) >> 25;
    var2 = (static_cast<int64_t>(c.dig_P8) * p) >> 19;
    p = ((p + var1 + var2) >> 8) + (static_cast<int64_t>(c.dig_P7) << 4);
    return static_cast<uint32_t>(p);
}

void bmp280_compensate(int32_t adc_T, int32_t adc_P, const Bmp280Calib& c,
                       float& tC, float& pHpa) {
    int32_t t_fine = 0;
    tC = static_cast<float>(bmp280_compensate_T(adc_T, c, t_fine)) / 100.0f;
    pHpa = static_cast<float>(bmp280_compensate_P(adc_P, c, t_fine)) / 25600.0f;
}

}  // namespace ks
