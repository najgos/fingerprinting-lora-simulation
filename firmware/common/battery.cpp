#include "battery.h"

#include <algorithm>
#include <cstdlib>

namespace {

constexpr int STEP_MV = 15;

}  // namespace

bool Battery::add(uint32_t millivolts) {
    values_[count_++ % VALUES] = std::min<uint32_t>(millivolts, UINT16_MAX);
    const uint32_t known = std::min(count_, VALUES);
    uint32_t sorted[VALUES];
    std::copy_n(values_, known, sorted);
    std::sort(sorted, sorted + known);
    // The mean of the three in the middle: when the values jump to and fro, one alone would do so too.
    const uint32_t middle = known / 2, first = middle - (known >= 3 ? 1 : 0), end = middle + (known >= 3 ? 2 : 1);
    uint32_t sum = 0;
    for (uint32_t i = first; i < end; i++) sum += sorted[i];
    const int mean = sum / (end - first);

    const bool becomes_steady = count_ == STAYS + 1;
    const bool may_change = count_ == 1 || count_ - changed_at_ >= STAYS;
    if (!may_change || std::abs(mean - shown_) < STEP_MV) return becomes_steady;
    shown_ = mean;
    changed_at_ = count_;
    return true;
}
