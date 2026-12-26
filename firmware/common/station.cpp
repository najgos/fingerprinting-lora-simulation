#include "station.h"

#include <algorithm>
#include <cstdlib>

namespace {

constexpr int MEMORY = 32;             // for so many cycles a station that was heard counts as there
constexpr uint32_t NEW_TURNS = 32;     // so many turns a station counts as new
constexpr uint32_t OFTEN = 4;          // one that is new or in step with nobody leaves out one turn in 4
constexpr uint32_t NOW_AND_THEN = 32;  // any other that misses a station: one in 32

// A frame may follow the one before a little earlier than after a period, or a station with a slow clock could not
// keep up: 1/1000 of the period in true time. The clocks are up to 40 millionths off, so less by the own clock.
constexpr int64_t EARLIER_PER_MILLION = 900;

// Cycles that begin less than this apart, and a thousandth of the period, are in step. The clocks drift less from frame
// to frame. Nobody has measured yet how late the radio chip tells that a frame has ended: with high spreading factors
// it may be more than this, 31 ms for SF 12 at 125 kHz by the source code of another driver. In a simulation of that
// the stations still found one cycle, but their cycles began up to three such delays apart.
constexpr int64_t IN_STEP_US = 2000;

int64_t round_down(int64_t number, int64_t divisor) {
    return number / divisor - (number % divisor < 0);
}

// A station stops listening LEAD_US before its own frame, and by then that of the station before it must have ended.
static_assert(LEAST_PAUSE_US > Station::LEAD_US);

}  // namespace

Station::Station(const StationFiles& files, int64_t now, uint32_t random)
    : number_(files.number), site_(files.plan.site), payload_(files.plan.radio.payload),
      period_ms_(files.plan.period_ms), period_(int64_t{period_ms_} * 1000), air_(time_on_air_us(files.plan.radio)),
      listen_until_(now + period_ + random % period_), earliest_end_(now + period_ + LEAD_US + air_), in_step_(now) {
    std::fill(heard_, heard_ + STATIONS, now - (MEMORY + 1) * period_);
}

// Goes to the cycle that is running at `now`.
void Station::go_on_to(int64_t now) {
    const int64_t cycles = round_down(now - begin_, period_);
    begin_ += cycles * period_;
    counter_ += static_cast<uint32_t>(cycles);
}

void Station::received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact) {
    Frame frame;
    if (!intact || !read_frame(bytes, size, site_, frame)) return;
    heard_[frame.station - 1] = end;

    const int64_t begin = end - static_cast<int64_t>(frame_end_us(frame.station, period_ms_));
    if (has_cycle_) {
        go_on_to(end);
        // How much later than here its cycle of the same number begins. More than three cycles say no more than three.
        const int64_t cycles = std::clamp<int64_t>(int64_t{frame.counter} - counter_, -3, 3);
        const int64_t later = begin - (begin_ + cycles * period_);
        const int64_t tolerance = IN_STEP_US + period_ / 1000;
        if (later > tolerance && !is_past(in_step_, end)) return;
        in_step_ = end;
        if (std::abs(later) <= tolerance && frame.station > number_) return;
    } else {
        has_cycle_ = true;
        in_step_ = end;
    }
    begin_ = begin;
    counter_ = frame.counter;
}

// The turn in the cycle `counter_`, or the first one after it that is allowed.
Station::Turn Station::next_turn() const {
    const int64_t end = begin_ + static_cast<int64_t>(frame_end_us(number_, period_ms_));
    const int64_t cycles = std::max<int64_t>(-round_down(end - earliest_end_, period_), 0);
    return {counter_ + static_cast<uint32_t>(cycles), end + cycles * period_};
}

int64_t Station::wake_at() const {
    return has_cycle_ ? next_turn().end - air_ - LEAD_US : listen_until_;
}

bool Station::run(int64_t now, uint32_t random, uint16_t battery, Transmission& transmission) {
    if (!has_cycle_) {
        if (now < listen_until_) return false;
        has_cycle_ = true;
        begin_ = now;
    }
    go_on_to(now);
    if (now < wake_at()) return false;

    const Turn turn = next_turn();
    const int64_t start = turn.end - air_;
    earliest_end_ = turn.end + period_ - period_ * EARLIER_PER_MILLION / 1'000'000;  // also after a turn left out
    if (start - now < SWITCH_US) return false;
    const bool leave_out = leaves_out(now, random);
    if (turns_ < NEW_TURNS) turns_++;
    if (leave_out) return false;

    transmission.start = start;
    transmission.bytes.resize(payload_);
    make_frame({site_, number_, turn.counter, battery}, transmission.bytes.data(), payload_);
    return true;
}

bool Station::is_past(int64_t heard, int64_t now) const {
    return now - heard > MEMORY * period_;
}

bool Station::leaves_out(int64_t now, uint32_t random) const {
    bool is_missing = false;
    for (int i = 0; i < STATIONS; i++) is_missing = is_missing || (i != number_ - 1 && is_past(heard_[i], now));
    const bool alone = is_past(in_step_, now);
    if (!is_missing && !alone) return false;
    if (turns_ == 0) return false;  // so the others soon know that it is there
    return random % (alone || turns_ < NEW_TURNS ? OFTEN : NOW_AND_THEN) == 0;
}
