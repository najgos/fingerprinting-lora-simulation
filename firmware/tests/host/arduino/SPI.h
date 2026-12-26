// As much of the SPI of the Arduino core as the library of the display needs. See played_arduino.cpp.
#pragma once

#include <cstdint>

#define SPI_HAS_TRANSACTION
#define MSBFIRST 1
#define SPI_MODE0 0
#define SPI_MODE1 1
#define SPI_MODE2 2
#define SPI_MODE3 3

struct SPISettings {
    SPISettings() = default;
    SPISettings(uint32_t hertz_, uint8_t, uint8_t mode_) : hertz(hertz_), mode(mode_) {}
    uint32_t hertz = 1'000'000;
    uint8_t mode = SPI_MODE0;
};

class SPIClass {
public:
    void begin() {}  // the pins are known already
    bool begin(int8_t sck, int8_t miso, int8_t mosi, int8_t ss);
    void beginTransaction(const SPISettings& settings);
    void endTransaction();
    uint8_t transfer(uint8_t byte);

private:
    int sck_ = -1, mosi_ = -1;
    bool is_taken_ = false;
};

extern SPIClass SPI;
