// The stations around a device, in step with each other from its power-up on.
#pragma once

#include <functional>

#include "../host/played_radio.h"
#include "plan.h"

// Not for several tasks at once. Every time is in microseconds since power-up.
class Air {
public:
    using Strength = std::function<Signal(uint8_t station, int64_t time)>;  // of a frame that ends then

    // `missing`: the number of the station that the device itself is, or 0.
    Air(const Plan& plan, uint8_t missing, Strength strength);

    int64_t next() const;           // when the next frame ends
    void send(PlayedRadio& radio);  // it arrives there

private:
    void go_on();

    const RadioSettings radio_;
    const uint32_t site_, period_ms_;
    const uint8_t missing_;
    const Strength strength_;
    uint32_t cycle_ = 0;
    uint8_t station_ = 0;
};
