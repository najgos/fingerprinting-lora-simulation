#include "cycle_clock.h"

CycleClock::CycleClock(uint32_t period_ms, int64_t now)
    : period_ms_(period_ms), period_(int64_t{period_ms} * 1000), begin_(now + period_) {}

void CycleClock::go_on_to(int64_t now) {
    if (now < begin_ + period_) return;
    const int64_t cycles = (now - begin_) / period_;
    begin_ += cycles * period_;
    cycle_ += static_cast<uint32_t>(cycles);
    counter_ += static_cast<uint32_t>(cycles);
}

// "The clock of a walk" in docs/device-files.md.
CycleClock::Heard CycleClock::received(int64_t end, const Frame& frame) {
    go_on_to(end);
    const int64_t begin = end - static_cast<int64_t>(frame_end_us(frame.station, period_ms_));
    const auto ahead = static_cast<int32_t>(frame.counter - counter_);

    if (!has_heard_ || ahead < -1 || ahead > 1) {
        // The cycle of the frame gets the next whole number after its place among the cycles so far. It has begun
        // already, and less than one period ago.
        if (begin >= begin_) cycle_++;
        begin_ = begin;
        counter_ = frame.counter;
        has_heard_ = true;
        return {cycle_, true};
    }
    if (ahead == 1) {
        cycle_++;
        counter_++;
    }
    begin_ = ahead == -1 ? begin + period_ : begin;
    return {ahead == -1 ? cycle_ - 1 : cycle_, false};
}

int64_t CycleClock::begin_of(uint32_t cycle) const {
    return begin_ + static_cast<int32_t>(cycle - cycle_) * period_;
}

uint32_t CycleClock::next(int64_t now) const {
    if (begin_ >= now) return cycle_;
    return cycle_ + static_cast<uint32_t>((now - begin_ + period_ - 1) / period_);
}
