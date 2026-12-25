// A walk or refresh walk: records the frames of the stations, the presses of the person at the checkpoints and the live
// position. Its rules are the duties of `walk.csv` in docs/device-files.md.
#pragma once

#include <vector>

#include "cycle_clock.h"
#include "live_position.h"
#include "recording.h"
#include "walk_files.h"

// What the person is told, and when.
struct WalkNews {
    enum Kind {
        fits,             // once at the beginning: a walk of `number` seconds has room
        waiting,          // it was started, and begins with the next cycle once a station is heard
        other_site,       // while waiting: only stations of another site are heard
        begin,            // cycle 0 has begun
        checkpoint,       // `number` comes next
        route_finished,   // no checkpoint comes next
        pressed,          // checkpoint `number`
        skipped,          // the same
        undone,           // the same
        position,         // `x`, `y`, and the `number` of stations heard
        full,             // the flash has no room: the walk is not started, or the receiver ends it
        time_over,        // after 24 hours the receiver ends the walk
        falling_behind,   // the positions are calculated far too slowly: the receiver ends the walk
        too_short,        // the walk ends before the first update is over: the program refuses its file
        saved,            // the whole walk is safe in the flash, and it is over
        closed,           // it was ended before cycle 0 had begun, and it is over
        failed,           // the flash could not be read or written: a walk under way is over
        no_number,        // no number is left for a new recording: the walk is not started
        refused           // the command makes no sense now
    };
    Kind kind;
    uint32_t number = 0;
    int32_t x = 0, y = 0;  // mm
};

class WalkView {
public:
    virtual ~WalkView() = default;
    virtual void show(const WalkNews& news) = 0;
};

// An update to be calculated.
struct UpdateRequest {
    const Map* map;
    bool is_first;  // of a walk
    uint32_t seed;  // of the walk, for its random numbers
    MeanRssi rssi;
};

// Calculates the positions while the walk goes on: on the board in a task of its own, of lower priority than receiving
// and storing. The flash holds it up as well. When both together take longer than the updates, the positions come later
// and later, but frames and presses do not wait for them.
class PositionTask {
public:
    virtual ~PositionTask() = default;

    // Only begins, and returns at once. The result comes later through `Walk::calculated`, and only then the next
    // request does.
    virtual void calculate(const UpdateRequest& request) = 0;
};

// What such a task does: the positions of one walk after the other, each with new particles and new random numbers.
class WalkPositions {
public:
    Position calculate(const UpdateRequest& request);  // blocks for a good part of a second

private:
    std::optional<RandomGenerator> random_;
    std::optional<LivePosition> live_;
};

// Any number of walks one after the other, each in a new file. Never waits and never reads a clock; every time is in
// microseconds of the receiver's own clock. The flash is used within `start` and `run`, which may take seconds then.
//
// What the board does, in a loop: it passes on everything that has happened in the meantime, in its order, frames and
// presses with the time at which they happened, then calls `run` when `wake_at()` has come. The radio goes on receiving
// during all calls.
class Walk {
public:
    // Walk number n, from 1, has the random numbers of `seed` + n - 1. `task` is only used with a map.
    Walk(Store& store, const WalkFiles& files, CycleClock& clock, PositionTask& task, WalkView& view, uint32_t seed);
    Walk(const Walk&) = delete;
    Walk& operator=(const Walk&) = delete;

    bool is_over() const { return state_ == State::none; }

    bool is_ending() const { return state_ == State::ending; }  // it was ended, but is not saved yet

    // What is known, for the screen.
    enum class Press { next, same, skip, undo };
    uint32_t point_of(Press press) const;  // the checkpoint that such a press concerns now; 0 when it makes no sense
    uint32_t seconds(int64_t now) const { return time_at(now) / 1000; }  // since cycle 0, until the end of the walk
    int64_t next_second(int64_t now) const { return moment_of((seconds(now) + uint64_t{1}) * 1000); }
    bool has_frames() const { return latest_frame_ > 0; }  // recorded in the latest walk
    const std::string& file_name() const { return recording_.name(); }  // of the latest walk
    uint32_t next_seed() const { return next_seed_; }                    // for the walk after the latest one

    // Then the map and its memory must stay: a calculation may still be running when the walk is over.
    bool needs_map() const { return !is_over() || is_calculating_; }

    // `end`: when the frame was completely received. `intact`: its checksum is right.
    void received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact, Signal signal);

    void calculated(const Position& position);  // the update requested last

    int64_t wake_at() const;  // may be another moment after every call
    void run(int64_t now);

    // The commands of the person. `now`: when the button was pressed.
    void start();
    void press(Press press, int64_t now);
    void finish(int64_t now);

private:
    enum class State {
        opening,   // after power-up: how much fits
        none,      // no walk
        started,   // the header is safe
        waiting,   // for cycle 0
        walking,
        ending     // the row of the end is still to come
    };
    struct Level {  // of a station in the running update
        uint32_t sum = 0, count = 0;  // of the raw numbers of the chip
    };
    struct FrameRows {  // which stations have one in a cycle
        int32_t cycle;
        uint8_t stations;
    };

    void show(WalkNews::Kind kind, uint32_t number = 0) { view_.show({kind, number}); }
    void go_on_to(int64_t now);
    void follow_clock(int64_t now);
    void begin();
    void take(const CycleClock::Heard& heard, uint8_t station, Signal signal);
    void end_update();
    void calculate_next();
    void end(uint32_t time);
    void end_when_full(uint32_t time);
    void fail(Status status);
    void show_next_point();

    int32_t cycle() const { return static_cast<int32_t>(clock_.cycle() - first_); }
    uint64_t update_end(uint32_t updates) const;
    uint32_t time_at(int64_t now) const;
    int64_t moment_of(uint64_t time) const;

    Status create_recording(uint32_t room);
    void store();
    void add(uint32_t time, const std::string& rest);
    std::string head() const;
    Status room_for_walk(uint32_t& bytes) const;
    uint32_t seconds_in(uint32_t bytes) const;
    uint32_t bytes_for_update() const;
    bool is_enough(uint32_t bytes) const;
    uint32_t bytes_to_end(uint32_t calculations) const;

    Store& store_;
    const WalkFiles& files_;
    CycleClock& clock_;
    PositionTask& task_;
    WalkView& view_;
    uint32_t next_seed_;

    State state_ = State::opening;
    Recording recording_;
    uint32_t frame_bytes_, press_bytes_, live_bytes_, end_bytes_;  // the longest rows; 0 for those that cannot come

    // The walk.
    uint32_t seed_ = 0;
    uint32_t first_ = 0;  // cycle 0 in the numbers of the clock
    std::optional<int64_t> foreign_since_;  // when the first frame of another site was received
    bool foreign_shown_ = false;
    FrameRows rows_[2]{};  // of the running cycle and the one before
    uint32_t latest_frame_ = 0, latest_press_ = 0, end_ = 0;  // times of rows
    std::vector<uint16_t> presses_;  // that count
    uint32_t next_point_ = 1;

    std::string pending_;     // rows not yet written
    bool store_now_ = false;  // they must be safe in the flash as soon as possible
    uint32_t left_ = 0;       // bytes of the room, without all rows so far

    // Updates and positions.
    uint32_t updates_ = 0;     // that are over
    uint32_t calculated_ = 0;  // of them
    Level levels_[STATIONS];
    std::vector<MeanRssi> uncalculated_;
    bool is_calculating_ = false;
    bool is_forgotten_ = false;    // what is calculated belongs to a walk that has failed
    bool shows_position_ = false;  // a station of the map was heard
};
