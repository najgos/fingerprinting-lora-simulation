// Plays a receiver during a scan: fake radio, buttons, and the time the flash takes.
#pragma once

#include <istream>
#include <string>
#include <vector>

#include "device_clock.h"
#include "scan.h"
#include "simulated_flash.h"

// The command `scan`, see "Interface" in .autopilot/DECISIONS.md. Exists before the flash is mounted, because the first
// flash operations can come from there. For tests there is one more event, `break`: from then on the flash cannot be read
// or written.
class ScanPlayer : public FlashTimer, public ScanView {
public:
    explicit ScanPlayer(SimulatedFlash& flash) : flash_(flash) {}

    // The result is what is wrong, or empty.
    std::string read(const std::vector<std::string>& options, std::istream& events);

    int play(Store& store, const std::string& plan);  // the exit code

    void before(FlashOperation operation) override;
    void show(const ScanNews& news) override;

private:
    struct Event {
        int64_t time;
        std::string word;
        std::vector<uint8_t> bytes;  // of a frame
        Signal signal{};
        Measurement measurement{};  // of `repeat`
        bool lost = false;          // the frame was not fetched from the chip in time
    };
    static bool read_event(const std::string& line, Event& event);
    void happens(Scan& scan, const Event& event);

    SimulatedFlash& flash_;
    DeviceClock clock_{0, 1};
    int64_t erase_us_ = 0, program_us_ = 0;
    std::vector<Event> events_;  // up to the first `finish` or `off`
    int64_t now_ = 0;
    size_t next_ = 0;     // the first event the receiver has not been told
    size_t fetched_ = 0;  // the first event after the latest flash operation
};
