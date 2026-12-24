// A light that shows a state by itself, also while the program is busy with the flash.
#pragma once

#include <atomic>
#include <cstdint>

class Led {
public:
    void begin(int pin);  // lit when the pin is high

    void light() { pattern_ = 0; }
    void blink(int times) { pattern_ = times; }  // so many times, a pause, again and again
    void blink_fast() { pattern_ = FAST; }

private:
    static constexpr int FAST = -1;
    void step();

    int pin_ = -1;
    uint32_t steps_ = 0;
    std::atomic<int> pattern_{0};
};
