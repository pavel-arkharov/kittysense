// BMP280 compensation formulas (Bosch BST-BMP280-DS001, section 3.11.3 / 8.2).
// Pure integer math, host-testable.
#pragma once

#include <cstdint>

namespace ks {

struct Bmp280Calib {
    uint16_t dig_T1; int16_t dig_T2; int16_t dig_T3;
    uint16_t dig_P1; int16_t dig_P2; int16_t dig_P3; int16_t dig_P4; int16_t dig_P5;
    int16_t dig_P6; int16_t dig_P7; int16_t dig_P8; int16_t dig_P9;
};

// Parses the 24-byte calibration block read from registers 0x88..0x9F.
Bmp280Calib bmp280_parse_calib(const uint8_t raw[24]);

// Builds 20-bit adc values from the 6 bytes read from 0xF7..0xFC.
void bmp280_parse_adc(const uint8_t raw[6], int32_t& adc_T, int32_t& adc_P);

// Returns temperature in 0.01 degC (5123 = 51.23 degC); sets t_fine.
int32_t bmp280_compensate_T(int32_t adc_T, const Bmp280Calib& c, int32_t& t_fine);

// Returns pressure in Pa as Q24.8 (value/256 = Pa). 0 on invalid calib.
uint32_t bmp280_compensate_P(int32_t adc_P, const Bmp280Calib& c, int32_t t_fine);

// Convenience: compensated degC and hPa.
void bmp280_compensate(int32_t adc_T, int32_t adc_P, const Bmp280Calib& c,
                       float& tC, float& pHpa);

}  // namespace ks
