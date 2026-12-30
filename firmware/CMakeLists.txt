cmake_minimum_required(VERSION 3.13)

set(PICO_BOARD pico_w CACHE STRING "Board")
include($ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake)

project(kittysense_fw C CXX ASM)
set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)

set(SENSOR "fake" CACHE STRING "Sensor backend: fake | bmp280")
set_property(CACHE SENSOR PROPERTY STRINGS fake bmp280)

pico_sdk_init()

if(SENSOR STREQUAL "fake")
  set(SENSOR_SRC src/sensors/fake_sensor.cpp)
elseif(SENSOR STREQUAL "bmp280")
  set(SENSOR_SRC src/sensors/bmp280_sensor.cpp)
else()
  message(FATAL_ERROR "SENSOR must be fake or bmp280 (got '${SENSOR}')")
endif()

# secrets.h is gitignored; allow override via -DSECRETS_FILE=... (e.g. wokwi/secrets.h)
# or fall back to the template so CI can build.
set(SECRETS_FILE "" CACHE FILEPATH "Optional path to secrets.h override")
if(SECRETS_FILE AND EXISTS ${SECRETS_FILE})
  configure_file(${SECRETS_FILE} ${CMAKE_CURRENT_BINARY_DIR}/gen/secrets.h COPYONLY)
  set(SECRETS_DIR ${CMAKE_CURRENT_BINARY_DIR}/gen)
elseif(EXISTS ${CMAKE_CURRENT_LIST_DIR}/secrets.h)
  set(SECRETS_DIR ${CMAKE_CURRENT_LIST_DIR})
else()
  message(WARNING "firmware/secrets.h missing - building with secrets.h.example placeholders")
  configure_file(secrets.h.example ${CMAKE_CURRENT_BINARY_DIR}/gen/secrets.h COPYONLY)
  set(SECRETS_DIR ${CMAKE_CURRENT_BINARY_DIR}/gen)
endif()

add_executable(kittysense
  src/main.cpp
  src/payload.cpp
  src/bmp280_compensation.cpp
  ${SENSOR_SRC})
target_include_directories(kittysense PRIVATE src ${SECRETS_DIR})
target_link_libraries(kittysense
  pico_stdlib
  hardware_i2c
  pico_cyw43_arch_lwip_threadsafe_background
  pico_lwip_mqtt)
pico_enable_stdio_usb(kittysense 1)
pico_enable_stdio_uart(kittysense 1)
pico_add_extra_outputs(kittysense)
set_target_properties(kittysense PROPERTIES OUTPUT_NAME kittysense-${SENSOR})
