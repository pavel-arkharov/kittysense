# Cached Pico SDK 2.1.1 + ARM GCC builder (mirrors .github/workflows/firmware.yml).
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates cmake g++ gcc-arm-none-eabi git libnewlib-arm-none-eabi \
      libstdc++-arm-none-eabi-newlib make ninja-build python3 \
    && rm -rf /var/lib/apt/lists/*

RUN git clone --depth 1 --branch 2.1.1 https://github.com/raspberrypi/pico-sdk.git /opt/pico-sdk \
    && git -C /opt/pico-sdk submodule update --init --depth 1

ENV PICO_SDK_PATH=/opt/pico-sdk
WORKDIR /repo
