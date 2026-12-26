#include "radio_settings.h"

#include <algorithm>

#include "frame.h"

namespace {

uint32_t symbol_us(const RadioSettings& radio) {
    return (8u << radio.spreading_factor) / (radio.bandwidth / 125000);  // 2^SF / bandwidth
}

}  // namespace

bool is_possible(uint32_t frequency, uint32_t bandwidth, uint32_t spreading_factor, uint32_t payload) {
    return frequency >= 863'000'000 && frequency <= 870'000'000 &&
           (bandwidth == 125'000 || bandwidth == 250'000 || bandwidth == 500'000) && spreading_factor >= 7 &&
           spreading_factor <= 12 && payload >= FRAME_BYTES && payload <= 255;
}

bool low_data_rate_optimisation(const RadioSettings& radio) {
    return symbol_us(radio) > 16000;
}

// The formula of Semtech (AN1200.13), as in the program: lorasim/radio.py.
uint32_t time_on_air_us(const RadioSettings& radio) {
    const int sf = radio.spreading_factor;
    const int bits = 8 * radio.payload - 4 * sf + 28 + 16;  // 16: the checksum
    const int bits_per_group = 4 * (sf - (low_data_rate_optimisation(radio) ? 2 : 0));
    const int groups = (std::max(bits, 0) + bits_per_group - 1) / bits_per_group;
    const uint32_t symbols = 8 + groups * 5;                    // 5: coding rate 4/5
    return (4 * 8 + 17 + 4 * symbols) * (symbol_us(radio) / 4);  // the preamble takes 8 + 4.25 symbols
}
