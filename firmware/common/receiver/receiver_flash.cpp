#include "receiver_flash.h"

namespace {

constexpr int64_t PATIENCE_US = 100'000;      // of the person who waits for the screen
constexpr int64_t LONGEST_WAIT_US = 100'000;  // a display that is stuck must not keep files from being written
constexpr int64_t STEP_US = 5'000;            // of a sleep: in a much shorter one the display could not go on

}  // namespace

void ReceiverFlash::let_display_finish() {
    if (!painter_.is_busy()) {
        held_up_since_ = NEVER;
        return;
    }
    const int64_t now = hardware_.now();
    if (held_up_since_ == NEVER) held_up_since_ = now;
    if (now - held_up_since_ < PATIENCE_US) return;
    while (painter_.is_busy() && hardware_.now() < now + LONGEST_WAIT_US) {
        hardware_.sleep_until(hardware_.now() + STEP_US);
    }
    held_up_since_ = NEVER;
}

template <typename Operation>
bool ReceiverFlash::stop_chip(const Operation& operation) {
    let_display_finish();
    const int64_t start = hardware_.now();
    const bool good = operation();
    busy_ += hardware_.now() - start;
    return good;
}

bool ReceiverFlash::read(uint32_t address, void* data, uint32_t size) {
    let_display_finish();
    return flash_.read(address, data, size);
}

bool ReceiverFlash::program(uint32_t address, const void* data, uint32_t size) {
    return stop_chip([&] { return flash_.program(address, data, size); });
}

bool ReceiverFlash::erase(uint32_t address) {
    return stop_chip([&] { return flash_.erase(address); });
}
