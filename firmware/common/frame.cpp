#include "frame.h"

#include <algorithm>

namespace {

constexpr uint32_t BATTERY_STEP = 20;  // mV

void write_number(uint32_t number, uint8_t* bytes) {
    for (int i = 0; i < 4; i++) bytes[i] = number >> (24 - 8 * i);
}

uint32_t number_at(const uint8_t* bytes) {
    uint32_t number = 0;
    for (int i = 0; i < 4; i++) number = number << 8 | bytes[i];
    return number;
}

}  // namespace

void make_frame(const Frame& frame, uint8_t* bytes, uint8_t payload) {
    std::fill(bytes, bytes + payload, 0);
    write_number(frame.site, bytes);
    bytes[4] = frame.station;
    write_number(frame.counter, bytes + 5);
    bytes[9] = std::min<uint32_t>((frame.battery + BATTERY_STEP / 2) / BATTERY_STEP, 255);
}

bool read_frame(const uint8_t* bytes, uint32_t size, Frame& frame) {
    if (size < FRAME_BYTES || bytes[4] < 1 || bytes[4] > STATIONS) return false;
    frame = {number_at(bytes), bytes[4], number_at(bytes + 5), static_cast<uint16_t>(bytes[9] * BATTERY_STEP)};
    return true;
}

bool read_frame(const uint8_t* bytes, uint32_t size, uint32_t site, Frame& frame) {
    return read_frame(bytes, size, frame) && frame.site == site;
}

uint64_t frame_end_us(uint8_t station, uint32_t period_ms) {
    return uint64_t{period_ms} * 1000 * (2 * station - 1) / (2 * STATIONS);
}
