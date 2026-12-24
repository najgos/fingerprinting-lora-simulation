#include "radio_settings.h"

#include <algorithm>

namespace {

uint32_t symbol_us(const RadioSettings& radio) {
    return (8u << radio.spreading_factor) / (radio.bandwidth / 125000);  // 2^SF / bandwidth
}

}  // namespace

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
