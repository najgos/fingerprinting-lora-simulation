// A scan: leads the person through the measurements of the plan and records the frames of the stations. Its rules are
// the duties of `scan.csv` in docs/device-files.md.
#pragma once

#include "cycle_clock.h"
#include "plan.h"
#include "recording.h"
#include "scan_files.h"

// What the person is told, and when.
struct ScanNews {
    enum Kind {
        fits,      // once at the beginning: of `left` measurements, neither complete nor skipped, `fitting` have room
        next,      // this measurement can be started now
        waiting,   // it was started, and begins with the next cycle
        begin,     // its first cycle has begun
        again,     // it begins anew, because the stations were heard for the first time, or were switched off and on
        done,      // it is complete, and safe in the flash
        finished,  // nothing is left; then `skipped` for every measurement skipped and not complete
        skipped,
        full,       // the flash has no room for this measurement or mark. The measurement shown stays the same
        failed,     // the flash could not be read or written. The measurement shown stays the same
        no_number,  // no number is left for a new recording. The measurement shown stays the same
        refused,    // the command makes no sense now
        closed      // the scan was left
    };
    Kind kind;
    Measurement measurement{};  // of `next` to `done`, and `skipped`
    uint32_t fitting = 0, left = 0;
};

class ScanView {
public:
    virtual ~ScanView() = default;
    virtual void show(const ScanNews& news) = 0;
};

// From power-up, or from the moment the person chooses the scan, to its end. Never waits and never reads a clock; every
// time is in microseconds of the receiver's own clock. The flash is used within these calls, and one of them may take
// seconds then.
//
// What the board does, in a loop: it passes on everything that has happened in the meantime, frames with the time at
// which they were received, then calls `run` when `wake_at()` has come. The radio goes on receiving during all calls.
class Scan {
public:
    Scan(Store& store, const Plan& plan, CycleClock& clock, ScanView& view);
    Scan(const Scan&) = delete;
    Scan& operator=(const Scan&) = delete;

    bool is_ready() const { return state_ != State::reading; }  // until then every command is refused

    // `end`: when the frame was completely received. `intact`: its checksum is right.
    void received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact, Signal signal);

    int64_t wake_at() const;  // may be another moment after every call
    void run(int64_t now);

    // What is known, for the screen, once `is_ready()`.
    const std::optional<Measurement>& shown() const { return target_; }  // or running; none when nothing is left
    bool is_running() const;                                             // from its start to its end
    uint32_t cycle() const;  // of the measurement, from 1, once its first one has begun
    uint8_t heard() const;   // in it so far: bit 0 for station 1
    std::optional<Measurement> first_open() const;  // the first of the plan neither complete nor skipped
    const std::optional<Measurement>& latest() const { return latest_; }  // the one completed last
    bool is_complete(Measurement m) const { return complete_.has(m); }
    bool is_skipped(Measurement m) const { return skipped_.has(m); }
    uint32_t left() const;  // neither complete nor skipped

    // The commands of the person. `seen`: the measurement on the screen when the button was pressed. When it is not
    // the one shown or running any more, the command is refused: it would hit another one.
    void start(Measurement seen);
    void skip_direction(Measurement seen);  // also while it is running
    void skip_node(Measurement seen);
    void go_to_next(Measurement seen);     // shows the first open one; not while a measurement is running
    void repeat(Measurement measurement);  // shows it; breaks off a running one
    void finish();                         // leaves the scan; no other call after it

private:
    enum class State {
        reading,    // the recordings
        shown,      // `target_`, or that the scan is finished
        started,    // the row of the start is safe
        waiting,    // for the cycle `first_`
        measuring,  // since the cycle `first_` has begun
        jumped,     // the running measurement has to begin again
        closed
    };
    struct Cycle {               // of a measurement; the bits and places are those of the stations
        uint8_t heard, written;  // written: into the file, but perhaps not synchronized
        Signal signals[STATIONS];
    };

    void read_on();
    void show(ScanNews::Kind kind) { view_.show({kind, target_.value_or(Measurement{})}); }
    void report(Status status);
    void go_on(std::optional<Measurement> target);
    void tell_what_fits();

    void begin(ScanNews::Kind kind);
    void end();
    Status break_off();
    void skip(Measurement seen, uint8_t first, uint8_t last);
    Status set_marks(uint8_t first, uint8_t last, bool skipped);
    Status store_marks(const MeasurementSet& marks);

    Status create_recording();
    Status open_recording();
    Status write_rows();
    Status check_room();
    uint32_t fitting(uint32_t free) const;
    uint32_t measurement_bytes() const;
    std::string row(uint8_t station, uint32_t seq) const;

    Store& store_;
    const Plan& plan_;
    CycleClock& clock_;
    ScanView& view_;

    State state_ = State::reading;
    MeasurementSet complete_, skipped_;
    bool marks_stored_ = false;           // the file of `skipped_` is in the flash
    std::unique_ptr<ScanReader> reader_;  // only while reading
    std::optional<Measurement> target_;   // the measurement shown or running; none when the scan is finished
    std::optional<Measurement> latest_;

    Recording recording_;
    std::string next_name_;  // of a new recording; empty when no number is left

    uint32_t first_ = 0;  // cycle of the measurement
    std::vector<Cycle> cycles_;
    uint32_t unwritten_ = 0;  // frames
};
