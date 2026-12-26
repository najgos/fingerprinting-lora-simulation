#include "light.h"

namespace {

constexpr int BLINK_STEPS = 4;  // half of them lit
constexpr int PAUSE_STEPS = 12;

}  // namespace

bool Light::step() {
    const int pattern = pattern_;
    steps_++;
    if (pattern == DARK) return false;
    if (pattern == STEADY) return true;
    if (pattern == FAST) return steps_ % 2 == 0;
    const int blinking = pattern * BLINK_STEPS;
    const int at = steps_ % (blinking + PAUSE_STEPS);
    return at < blinking && at % BLINK_STEPS < BLINK_STEPS / 2;
}
