// The settings of the radio, the same in all five devices. Besides the values here these are fixed: coding rate 4/5, a
// preamble of 8 symbols, explicit header, checksum on, IQ not inverted.
#pragma once

#include <cstdint>

struct RadioSettings {
    uint32_t frequency;        // Hz
    uint32_t bandwidth;        // Hz: 125000, 250000 or 500000
    uint8_t spreading_factor;  // 7 to 12
    int8_t power;              // dBm, as the chip takes it: whole, rounded down
    uint8_t payload;           // bytes of a frame, 10 to 255

    bool operator==(const RadioSettings& other) const {
        return frequency == other.frequency && bandwidth == other.bandwidth && power == other.power &&
               spreading_factor == other.spreading_factor && payload == other.payload;
    }
};

// Whether the devices can use these numbers from a file.
bool is_possible(uint32_t frequency, uint32_t bandwidth, uint32_t spreading_factor, uint32_t payload);

bool low_data_rate_optimisation(const RadioSettings& radio);  // on for symbols longer than 16 ms

uint32_t time_on_air_us(const RadioSettings& radio);  // of one frame, exact
