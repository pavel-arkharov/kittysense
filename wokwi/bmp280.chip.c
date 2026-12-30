// Wokwi custom chip: Bosch BMP280 I2C temperature & pressure sensor (0x76).
// Uses clean linear calibration coefficients (dig_T2=16384, dig_P1=32768,
// others=0) so the chip maps slider (°C, hPa) -> 20-bit raw ADC in two lines
// without duplicating Bosch's forward compensation math from firmware/.

#include "wokwi-api.h"
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>

#define BMP280_ADDR      0x76
#define BMP280_CHIP_ID   0x58
#define BMP280_ADC_BITS  20
#define BMP280_ADC_SPAN  (1 << BMP280_ADC_BITS)       // 1048576 (pressure offset in Bosch formula)
#define BMP280_ADC_MAX   (BMP280_ADC_SPAN - 1)        // 1048575 (20-bit unsigned ADC max)
#define REG_CALIB_START  0x88
#define REG_CALIB_LEN    24
#define REG_ID           0xD0
#define REG_STATUS       0xF3
#define REG_CTRL_MEAS    0xF4
#define REG_CONFIG       0xF5
#define REG_DATA_START   0xF7
#define REG_DATA_LEN     6

// Linear calibration block (0x88..0x9F): dig_T2 = 16384 (0x4000), dig_P1 = 32768 (0x8000), rest 0.
// With these coefficients, Bosch's integer formulas (firmware/src/bmp280_compensation.cpp) reduce to:
//   T: t_fine = ((adc_T >> 3) * 16384) >> 11 = adc_T & ~7
//      T_c    = ((t_fine * 5 + 128) >> 8) / 100  =>  adc_T = T_c * (100 * 256 / 5) = T_c * 5120
//   P: var1   = ((2^47) * 32768) >> 33 = 2^29
//      P_q248 = (((2^20 - adc_P) * 2^31 * 3125) / 2^29) >> 8 = (2^20 - adc_P) * 12500 / 256
//      P_hPa  = P_q248 / 25600 = (2^20 - adc_P) * 125 / 65536
static const float  kTempCountsPerC   = (100.0f * 256.0f) / 5.0f;  // 5120.0
static const double kPressCountsPerHpa = 65536.0 / 125.0;          // 524.288 (double avoids float32 rounding)

static const uint8_t kCalibRegs[REG_CALIB_LEN] = {
  0x00, 0x00,  // dig_T1 = 0
  0x00, 0x40,  // dig_T2 = 16384
  0x00, 0x00,  // dig_T3 = 0
  0x00, 0x80,  // dig_P1 = 32768 (dig_P2..dig_P9 zero-initialized)
};

typedef struct {
  uint32_t temp_attr;
  uint32_t press_attr;
  uint8_t  reg_ptr;
  bool     expect_reg_addr;
  uint8_t  ctrl_meas;
  uint8_t  config;
  uint8_t  data[REG_DATA_LEN];
} chip_state_t;

static int32_t clamp20(int32_t v) {
  if (v < 0) return 0;
  if (v > BMP280_ADC_MAX) return BMP280_ADC_MAX;
  return v;
}

static void encode_sample(float temp_c, float press_hpa, uint8_t out[REG_DATA_LEN]) {
  // Invert the reduced linear Bosch formulas above (+0.5 rounds to nearest integer).
  int32_t adc_t = clamp20((int32_t)(temp_c * kTempCountsPerC + 0.5f));
  int32_t adc_p = clamp20(BMP280_ADC_SPAN - (int32_t)(press_hpa * kPressCountsPerHpa + 0.5));

  out[0] = (uint8_t)((adc_p >> 12) & 0xFF);
  out[1] = (uint8_t)((adc_p >> 4) & 0xFF);
  out[2] = (uint8_t)((adc_p & 0x0F) << 4);
  out[3] = (uint8_t)((adc_t >> 12) & 0xFF);
  out[4] = (uint8_t)((adc_t >> 4) & 0xFF);
  out[5] = (uint8_t)((adc_t & 0x0F) << 4);
}

static bool on_i2c_connect(void *user_data, uint32_t address, bool read) {
  (void)address;
  chip_state_t *chip = (chip_state_t *)user_data;
  if (!read) {
    chip->expect_reg_addr = true;
  } else if (chip->reg_ptr >= REG_DATA_START && chip->reg_ptr < REG_DATA_START + REG_DATA_LEN) {
    encode_sample(attr_read_float(chip->temp_attr), attr_read_float(chip->press_attr), chip->data);
  }
  return true;
}

static bool on_i2c_write(void *user_data, uint8_t data) {
  chip_state_t *chip = (chip_state_t *)user_data;
  if (chip->expect_reg_addr) {
    chip->reg_ptr = data;
    chip->expect_reg_addr = false;
  } else {
    if (chip->reg_ptr == REG_CTRL_MEAS) chip->ctrl_meas = data;
    else if (chip->reg_ptr == REG_CONFIG) chip->config = data;
    chip->expect_reg_addr = true;
  }
  return true;
}

static uint8_t on_i2c_read(void *user_data) {
  chip_state_t *chip = (chip_state_t *)user_data;
  uint8_t reg = chip->reg_ptr++;
  if (reg == REG_ID) return BMP280_CHIP_ID;
  if (reg == REG_STATUS) return 0x00;
  if (reg == REG_CTRL_MEAS) return chip->ctrl_meas;
  if (reg == REG_CONFIG) return chip->config;
  if (reg >= REG_CALIB_START && reg < REG_CALIB_START + REG_CALIB_LEN) {
    return kCalibRegs[reg - REG_CALIB_START];
  }
  if (reg >= REG_DATA_START && reg < REG_DATA_START + REG_DATA_LEN) {
    return chip->data[reg - REG_DATA_START];
  }
  return 0x00;
}

static void on_i2c_disconnect(void *user_data) {
  chip_state_t *chip = (chip_state_t *)user_data;
  chip->expect_reg_addr = true;
}

void chip_init(void) {
  chip_state_t *chip = (chip_state_t *)calloc(1, sizeof(chip_state_t));
  chip->expect_reg_addr = true;
  chip->temp_attr = attr_init_float("temperature", 22.0f);
  chip->press_attr = attr_init_float("pressure", 1013.25f);
  encode_sample(22.0f, 1013.25f, chip->data);

  pin_init("VCC", INPUT);
  pin_init("GND", INPUT);

  const i2c_config_t i2c_config = {
    .user_data = chip,
    .address = BMP280_ADDR,
    .scl = pin_init("SCL", INPUT),
    .sda = pin_init("SDA", INPUT),
    .connect = on_i2c_connect,
    .read = on_i2c_read,
    .write = on_i2c_write,
    .disconnect = on_i2c_disconnect,
  };
  i2c_init(&i2c_config);
}
