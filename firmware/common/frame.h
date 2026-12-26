// The frames of the stations: their bytes, and their place in the cycle.
#pragma once

#include <cstdint>

constexpr uint8_t STATIONS = 4;
constexpr uint8_t FRAME_BYTES = 10;  // a longer payload is filled up with zeros

struct Frame {
    uint32_t site;
    uint8_t station;   // 1 to 4
    uint32_t counter;  // of the cycle
    uint16_t battery;  // mV; travels in steps of 20
};

struct Signal {  // as the radio chip reports it
    uint8_t rssi;  // RssiPkt, in steps of -0.5 dBm
    int8_t snr;    // SnrPkt, in steps of 0.25 dB
};

void make_frame(const Frame& frame, uint8_t* bytes, uint8_t payload);  // `payload` bytes, at least FRAME_BYTES

// False when these bytes are no frame, or none of this site.
bool read_frame(const uint8_t* bytes, uint32_t size, Frame& frame);
bool read_frame(const uint8_t* bytes, uint32_t size, uint32_t site, Frame& frame);

// When the frame of a station ends, counted from the beginning of the cycle. The ends are a quarter of a period apart.
uint64_t frame_end_us(uint8_t station, uint32_t period_ms);
