#include "buttons.h"

#include <algorithm>

namespace {

constexpr int64_t BOUNCE_US = 20'000;
constexpr int64_t FIRST_REPEAT_US = 500'000, REPEAT_US = 100'000;

// Steps at a time, in parts of ONE_STEP: one at first, after a second more and more, twice as many every 3 s. So 1000
// measurements take 15 s, and the 160,000 of the largest plan 38 s.
constexpr uint32_t ONE_STEP = 1024;
constexpr uint32_t TIMES_AT_FIRST_SPEED = 10, GROWTH = 43;  // by a 43rd each time

}  // namespace

bool Buttons::changed(Button button, bool is_low, int64_t time) {
    Pin& pin = pins_[static_cast<uint8_t>(button)];
    if (is_low == pin.is_low) return false;
    const bool was_quiet = time - pin.since >= BOUNCE_US;
    pin = {is_low, time};
    if (!is_low || !was_quiet) return false;
    pressed_ = &pin;
    press_ = time;
    repeats_ = false;
    return true;
}

void Buttons::repeat() {
    if (pressed_ == nullptr) return;
    repeats_ = true;
    next_ = press_ + FIRST_REPEAT_US;
    times_ = rest_ = 0;
    speed_ = ONE_STEP;
}

void Buttons::stop() {
    repeats_ = false;
}

int64_t Buttons::wake_at() const {
    // While the pin is high the button was let go, or it bounces. In the second case it is low again soon. The short
    // contacts in the bouncing of a button let go must not count either.
    if (!repeats_ || !pressed_->is_low) return NEVER;
    return std::max(next_, pressed_->since + BOUNCE_US);
}

uint32_t Buttons::run(int64_t now) {
    if (now < wake_at()) return 0;
    if (++times_ > TIMES_AT_FIRST_SPEED) speed_ += speed_ / GROWTH;
    next_ = now + REPEAT_US;  // when the receiver was held up, the steps in between are not made up for
    rest_ += speed_;
    const uint32_t steps = rest_ / ONE_STEP;
    rest_ %= ONE_STEP;
    return steps;
}
