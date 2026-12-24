// A station: when it sends which frame. The four stations have no master. Each one listens whenever it does not send,
// and takes over the cycle and its counter from every station of its site that is ahead of it:
//  - Ahead is whose cycle 0 lies earlier, so whose counter reaches the same number first. Groups of stations that meet
//    become one in this way.
//  - Stations in step follow the ones with lower numbers. That corrects the drift of the clocks.
//  - After power-up a station listens for one to two periods. If it hears nobody, it begins at counter 0.
//  - Two stations that send at the same moment do not hear each other. So a station that misses another one leaves out
//    a turn at random now and then, and listens.
//  - Whoever is ahead may still not be heard, because its frames always overlap others. So a station that has long been
//    in step with nobody gives way: it takes over the next cycle it hears, also one that is behind.
#pragma once

#include <vector>

#include "station_files.h"

struct Transmission {
    int64_t start;               // when the first symbol leaves the antenna
    std::vector<uint8_t> bytes;  // the frame
};

// Never waits and never reads a clock. Every time is in microseconds of the station's own clock, which must not
// overflow. The random numbers use all 32 bits. The events come in the order in which they happened.
//
// What the board does, in a loop: it listens, passes every frame to `received` and calls `run` at `wake_at()`, which
// may be another moment after each of these calls. When `run` wants to send, the board stops listening, sends exactly at
// the moment asked for, and listens again. Around that moment nothing may hold it up, e.g. erasing the flash.
class Station {
public:
    static constexpr int64_t LEAD_US = 2000;    // from `wake_at()` to the start of the frame
    static constexpr int64_t SWITCH_US = 1000;  // of it the radio needs to go from listening to sending

    Station(const StationFiles& files, int64_t now, uint32_t random);

    // A frame was received, `end` is when it ended. `intact`: its checksum is right.
    void received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact);

    int64_t wake_at() const;

    // True when a frame is to be sent. Called too late for its turn, more than LEAD_US - SWITCH_US after `wake_at()`,
    // the station leaves it out. `battery` in mV.
    bool run(int64_t now, uint32_t random, uint16_t battery, Transmission& transmission);

private:
    struct Turn {
        uint32_t counter;
        int64_t end;  // of the frame
    };
    Turn next_turn() const;
    void go_on_to(int64_t now);
    bool is_past(int64_t heard, int64_t now) const;
    bool leaves_out(int64_t now, uint32_t random) const;

    uint8_t number_;
    uint32_t site_;
    uint8_t payload_;
    uint32_t period_ms_;
    int64_t period_, air_;  // the length of a cycle and of a frame

    int64_t listen_until_;     // after power-up, if nobody is heard
    bool has_cycle_ = false;   // it has heard somebody, or begun by itself
    int64_t begin_ = 0;        // of the cycle `counter_`, the one of the latest event
    uint32_t counter_ = 0;
    int64_t earliest_end_;     // of the next frame
    uint32_t turns_ = 0;       // so far, counted up to NEW_TURNS
    int64_t heard_[STATIONS];  // when each station was heard last
    int64_t in_step_;          // when a station with the same cycle was heard last, at first the power-up
};
