#include "walk_files.h"

#include <algorithm>
#include <cmath>

namespace {

// "Header" of `walk.csv` in the document. `lrintf` rounds a half to the even number.
uint32_t frames_without_map(uint32_t period_ms) {
    return std::max(1L, std::lrintf(2000.0f / period_ms));
}

}  // namespace

void WalkFiles::take_from(const Plan& plan) {
    site = plan.site;
    radio = plan.radio;
    period_ms = plan.period_ms;
    frames = frames_without_map(plan.period_ms);
}

void WalkFiles::take_from(const Map& chosen) {
    map = chosen;
    site = chosen.header.site;
    radio = chosen.radio();
    period_ms = chosen.header.period_ms;
    frames = chosen.header.frames;
}
