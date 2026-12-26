#include "receiver_flash.h"

namespace {

constexpr int64_t PATIENCE_US = 100'000;      // of the person who waits for the screen
constexpr int64_t LONGEST_WAIT_US = 100'000;  // a display that is stuck must not keep files from being written
constexpr int64_t STEP_US = 1'000;

}  // namespace

template <typename Operation>
bool ReceiverFlash::operate(const Operation& operation) {
    if (!painter_.is_busy()) held_up_since_ = NEVER;
    else if (held_up_since_ == NEVER) held_up_since_ = hardware_.now();
    if (held_up_since_ != NEVER && hardware_.now() - held_up_since_ >= PATIENCE_US) {
        const int64_t until = hardware_.now() + LONGEST_WAIT_US;
        while (painter_.is_busy() && hardware_.now() < until) hardware_.sleep_until(hardware_.now() + STEP_US);
        held_up_since_ = NEVER;
    }
    const int64_t start = hardware_.now();
    const bool good = operation();
    busy_ += hardware_.now() - start;
    return good;
}

bool ReceiverFlash::program(uint32_t address, const void* data, uint32_t size) {
    return operate([&] { return flash_.program(address, data, size); });
}

bool ReceiverFlash::erase(uint32_t address) {
    return operate([&] { return flash_.erase(address); });
}
