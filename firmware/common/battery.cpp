#include "battery.h"

#include <algorithm>
#include <cstdlib>

namespace {

constexpr int STEP_MV = 15;

}  // namespace

bool Battery::add(uint32_t millivolts) {
    values_[count_++ % VALUES] = std::min<uint32_t>(millivolts, UINT16_MAX);
    const uint32_t known = std::min(count_, VALUES);
    uint32_t sorted[VALUES]{};
    std::copy_n(values_, known, sorted);
    std::sort(sorted, sorted + known);
    const int middle = sorted[known / 2];

    const bool becomes_steady = count_ == STAYS + 1;
    const bool may_change = count_ == 1 || count_ - changed_at_ >= STAYS;
    if (!may_change || std::abs(middle - shown_) < STEP_MV) return becomes_steady;
    shown_ = middle;
    changed_at_ = count_;
    return true;
}
