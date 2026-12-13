// Reference values from the Bosch BMP280 datasheet (BST-BMP280-DS001, 3.12
// "Calculating pressure and temperature" worked example).
#include "bmp280_compensation.h"
#include "check.h"
using namespace ks;
int main() {
    Bmp280Calib c{27504, 26435, -1000, 36477, -10685, 3024, 2855, 140, -7, 15500, -14600, 6000};
    int32_t adcT = 519888, adcP = 415148, tf = 0;
    CHECK(bmp280_compensate_T(adcT, c, tf) == 2508);  // 25.08 degC
    CHECK(tf == 128422);
    uint32_t p = bmp280_compensate_P(adcP, c, tf);
    CHECK(p == 25767233);  // Q24.8; int64 path = 100653.25 Pa
    CHECK_NEAR(p / 256.0, 100653.27, 0.05);  // datasheet (double path) value
    float t, ph;
    bmp280_compensate(adcT, adcP, c, t, ph);
    CHECK_NEAR(t, 25.08, 1e-4);
    CHECK_NEAR(ph, 1006.5327, 1e-3);

    // Raw register parsing round-trip.
    uint8_t calib[24];
    const uint16_t vals[12] = {27504, 26435, (uint16_t)-1000, 36477, (uint16_t)-10685, 3024,
                               2855, 140, (uint16_t)-7, 15500, (uint16_t)-14600, 6000};
    for (int i = 0; i < 12; ++i) { calib[2 * i] = vals[i] & 0xFF; calib[2 * i + 1] = vals[i] >> 8; }
    Bmp280Calib pc = bmp280_parse_calib(calib);
    CHECK(pc.dig_T1 == 27504 && pc.dig_T3 == -1000 && pc.dig_P1 == 36477 && pc.dig_P8 == -14600);
    uint8_t adc[6] = {
        (uint8_t)(adcP >> 12), (uint8_t)(adcP >> 4), (uint8_t)((adcP & 0xF) << 4),
        (uint8_t)(adcT >> 12), (uint8_t)(adcT >> 4), (uint8_t)((adcT & 0xF) << 4)};
    int32_t t2, p2;
    bmp280_parse_adc(adc, t2, p2);
    CHECK(t2 == adcT && p2 == adcP);

    Bmp280Calib zero{};
    CHECK(bmp280_compensate_P(adcP, zero, tf) == 0);
    DONE();
}
