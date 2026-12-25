// A scan: leads the person through the measurements of the plan and records the frames of the stations. Its rules are
// the duties of `scan.csv` in docs/device-files.md.
#pragma once

#include "cycle_clock.h"
#include "plan.h"
#include "scan_files.h"

struct Signal {  // as the radio chip reports it
    uint8_t rssi;  // RssiPkt, in steps of -0.5 dBm
    int8_t snr;    // SnrPkt, in steps of 0.25 dB
};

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
        full,     // the flash has no room for this measurement or mark. The measurement shown stays the same
        failed,   // the flash could not be read or written, or no number is left for a new recording. The measurement
                  // shown stays the same
        refused,  // the command makes no sense now
        closed    // the scan was left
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

    // The commands of the person.
    void start();           // the measurement shown
    void skip_direction();  // of the measurement shown, also while it is running
    void skip_node();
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
    std::optional<Measurement> first_open() const;
    void tell_what_fits();

    void begin(ScanNews::Kind kind);
    void end();
    Status break_off();
    void skip(uint8_t first, uint8_t last);
    Status set_marks(uint8_t first, uint8_t last, bool skipped);
    Status store_marks(const MeasurementSet& marks);

    Status create_recording();
    Status open_recording();
    Status write(const std::string& text);
    Status write_rows();
    Status commit();
    void drop_writer();
    Status free_blocks(uint32_t& blocks);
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

    std::string name_, next_name_;    // of the recording, empty while there is none; and of a new one
    uint32_t size_ = 0;               // of the recording, with what is not committed
    uint32_t committed_size_ = 0;
    std::unique_ptr<Writer> writer_;  // of the recording
    bool needs_line_end_ = true;      // the last line of the recording may be cut

    uint32_t first_ = 0;  // cycle of the measurement
    std::vector<Cycle> cycles_;
    uint32_t unwritten_ = 0;  // frames
};
