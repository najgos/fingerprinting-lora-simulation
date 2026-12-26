#include "air.h"

namespace {

constexpr int64_t BEGIN_US = 100'000;     // of the first cycle
constexpr uint32_t FIRST_COUNTER = 1000;  // the stations have been there for a while
constexpr uint16_t BATTERY_MV = 3900;

}  // namespace

Air::Air(const Plan& plan, uint8_t missing, Strength strength)
    : radio_(plan.radio), site_(plan.site), period_ms_(plan.period_ms), missing_(missing),
      strength_(std::move(strength)) {
    go_on();
}

void Air::go_on() {
    do {
        if (++station_ <= STATIONS) continue;
        station_ = 1;
        cycle_++;
    } while (station_ == missing_);
}

int64_t Air::next() const {
    return BEGIN_US + int64_t{1000} * period_ms_ * cycle_ + static_cast<int64_t>(frame_end_us(station_, period_ms_));
}

void Air::send(PlayedRadio& radio) {
    std::vector<uint8_t> bytes(radio_.payload);
    make_frame({site_, station_, FIRST_COUNTER + cycle_, BATTERY_MV}, bytes.data(), radio_.payload);
    radio.arrive(radio_, bytes, strength_(station_, next()), true, next());
    go_on();
}
