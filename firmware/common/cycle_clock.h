// The time of the cycles as the receiver follows it, for scans and walks. The cycles go on by the receiver's own clock
// when nothing is heard, and every frame of a station corrects them.
//
// The cycles have numbers of their own, without a gap: when the counter of the stations jumps because they were
// switched off and on, the numbers go on. They may wrap around, so compare them by their difference.
#pragma once

#include <cstdint>

#include "frame.h"

// Of `wake_at` of scans and walks: at once, or only when something else has happened.
constexpr int64_t NOW = INT64_MIN, NEVER = INT64_MAX;

// Never reads a clock. Every time is in microseconds of the receiver's own clock. The calls come in the order of their
// times.
class CycleClock {
public:
    // Until a station is heard the first cycle, number 0, begins one period after `now`: so long the receiver listens
    // before it goes by its own clock.
    CycleClock(uint32_t period_ms, int64_t now);

    void go_on_to(int64_t now);

    struct Heard {
        uint32_t cycle;  // the cycle of the frame: the running one or the one before
        bool jumped;     // it is the first one heard, or its counter differs by more than one from the running cycle
    };
    Heard received(int64_t end, const Frame& frame);  // `end`: when the frame was completely received

    bool has_heard() const { return has_heard_; }  // a station, since the beginning

    // The running cycle. After a correction it may begin a little later than now, but its number never goes down.
    uint32_t cycle() const { return cycle_; }
    int64_t begin_of(uint32_t cycle) const;

    uint32_t next(int64_t now) const;  // the first cycle that begins at `now` or later

private:
    uint32_t period_ms_;
    int64_t period_;
    uint32_t cycle_ = 0;
    int64_t begin_;         // of the running cycle
    uint32_t counter_ = 0;  // of the stations in the running cycle, once one was heard
    bool has_heard_ = false;
};
