// What the light of a device says. A timer asks for each step, so that it goes on while the program is busy.
#pragma once

#include <atomic>
#include <cstdint>

class Light {
public:
    static constexpr uint32_t STEP_MS = 100;

    void dark() { pattern_ = DARK; }
    void light() { pattern_ = STEADY; }
    void blink(int times) { pattern_ = times; }  // so many times, a pause, again and again
    void blink_fast() { pattern_ = FAST; }

    bool step();  // whether it is lit in the next step

private:
    static constexpr int DARK = 0, FAST = -1, STEADY = -2;

    uint32_t steps_ = 0;
    std::atomic<int> pattern_{DARK};  // until the program knows what to say
};
