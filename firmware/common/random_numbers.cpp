#include "random_numbers.h"

#include <cmath>

namespace {

uint32_t rotated(uint32_t bits, int left) {
    return bits << left | bits >> (32 - left);
}

}  // namespace

// The state comes from splitmix64, as the authors of the generator advise: it is never all zeros.
RandomGenerator::RandomGenerator(uint32_t seed) {
    uint64_t sum = seed;
    for (int i = 0; i < 4; i += 2) {
        sum += 0x9E3779B97F4A7C15;
        uint64_t bits = (sum ^ sum >> 30) * 0xBF58476D1CE4E5B9;
        bits = (bits ^ bits >> 27) * 0x94D049BB133111EB;
        bits ^= bits >> 31;
        state_[i] = static_cast<uint32_t>(bits);
        state_[i + 1] = static_cast<uint32_t>(bits >> 32);
    }
}

uint32_t RandomGenerator::next() {
    uint32_t(&s)[4] = state_;
    const uint32_t number = rotated(s[0] + s[3], 7) + s[0];
    const uint32_t shifted = s[1] << 9;
    s[2] ^= s[0];
    s[3] ^= s[1];
    s[1] ^= s[2];
    s[0] ^= s[3];
    s[2] ^= shifted;
    s[3] = rotated(s[3], 11);
    return number;
}

float RandomGenerator::uniform() {
    return static_cast<float>(next() >> 8) * (1.0f / 16777216.0f);
}

// Two uniform numbers give two normal ones (Box and Muller).
float RandomGenerator::normal() {
    if (has_spare_) {
        has_spare_ = false;
        return spare_;
    }
    const float radius = std::sqrt(-2.0f * std::log(1.0f - uniform()));
    const float angle = 6.2831853f * uniform();
    spare_ = radius * std::sin(angle);
    has_spare_ = true;
    return radius * std::cos(angle);
}
