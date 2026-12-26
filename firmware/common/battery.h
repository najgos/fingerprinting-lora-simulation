// The voltage of a battery without its short dips and its noise.
#pragma once

#include <cstdint>

class Battery {
public:
    static constexpr int64_t EVERY_US = 500'000;  // so often it is to be measured

    // The result: whether `millivolts` has changed. It is the median of the last 9 values, and stays as long as that
    // median is less than 15 mV away.
    bool add(uint32_t millivolts);
    uint16_t millivolts() const { return shown_; }  // 0 before the first value

private:
    static constexpr uint32_t VALUES = 9;

    uint32_t values_[VALUES]{};
    uint32_t count_ = 0;  // of all values so far
    uint16_t shown_ = 0;
};
