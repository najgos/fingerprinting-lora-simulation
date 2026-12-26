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
    std::copy_n(values_, VALUES, sorted);
    std::nth_element(sorted, sorted + known / 2, sorted + known);
    const int median = sorted[known / 2];
    if (count_ > 1 && std::abs(median - shown_) < STEP_MV) return false;
    shown_ = median;
    return true;
}
