// Sensor abstraction. Implementation chosen at build time (CMake SENSOR=fake|bmp280).
#pragma once

namespace ks {

class ISensor {
public:
    virtual ~ISensor() = default;
    virtual bool init() = 0;
    virtual bool read(float& tC, float& pHpa) = 0;
};

// Returns the sensor compiled into this build.
ISensor& make_sensor();

}  // namespace ks
