// The voltage of a battery without its short dips and its noise.
#pragma once

#include <cstdint>

constexpr uint16_t WEAK_BATTERY = 3500;  // mV; below it a battery is weak, in every device

class Battery {
public:
    static constexpr int64_t EVERY_US = 500'000;  // so often it is to be measured

    // The result: whether `millivolts` or `is_steady` has changed. The voltage is the middle one of the last values. It
    // stays for at least 5 s, and as long as it would change by less than 15 mV.
    bool add(uint32_t millivolts);
    uint16_t millivolts() const { return shown_; }  // 0 before the first value
    bool is_steady() const { return count_ > STAYS; }  // before that a dip of the power-up can still be in it

private:
    static constexpr uint32_t VALUES = 11;
    static constexpr uint32_t STAYS = 11;  // values: 5 s, also on a screen that was late with the first one
    static_assert(STAYS >= VALUES);        // the first voltage goes only when the others outweigh it

    uint32_t values_[VALUES]{};
    uint32_t count_ = 0;       // of all values so far
    uint32_t changed_at_ = 0;  // `count_` when `shown_` changed
    uint16_t shown_ = 0;
};
