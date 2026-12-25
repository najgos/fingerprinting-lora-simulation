// Plays a receiver during a scan or a walk: fake radio, buttons, its clock, and the time the flash takes.
#pragma once

#include <istream>
#include <string>
#include <vector>

#include "device_clock.h"
#include "recording.h"
#include "simulated_flash.h"

// What the commands `scan` and `walk` have in common, see "Interface" in .autopilot/DECISIONS.md. Exists before the
// flash is mounted, because the first flash operations can come from there. For tests there is one more event, `break`:
// from then on the flash cannot be read or written.
class ReceiverPlayer : public FlashTimer {
public:
    // The result is what is wrong, or empty.
    std::string read(const std::vector<std::string>& options, std::istream& events);

    void before(FlashOperation operation) override;

protected:
    ReceiverPlayer(SimulatedFlash& flash, std::string name) : flash_(flash), name_(std::move(name)) {}

    virtual bool read_option(const std::string&, const std::string&) { return false; }
    virtual bool is_command(const std::string& text) const = 0;  // of the person
    virtual bool is_last(const std::string& command) const { return command == "off"; }  // later events do not count

    // The logic. All times but `now_` are those of the receiver's own clock.
    virtual void received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) = 0;
    virtual void press(int64_t now, const std::string& command) = 0;
    virtual int64_t wake_at() const = 0;
    virtual void run(int64_t now) = 0;

    // Up to the last event and what is due then. With `to_the_end` also what comes later by itself.
    void play_events(bool to_the_end = false);

    int64_t own_time() const { return clock_.shown_at(now_); }

    int64_t now_ = 0;  // in the time of the events
    DeviceClock clock_{0, 1};
    bool silent_ = false;  // after the end of stdin only an error is shown

private:
    struct Event {
        int64_t time;
        std::string word;            // or the whole text of a command
        std::vector<uint8_t> bytes;  // of a frame
        Signal signal{};
        bool lost = false;  // the frame was not fetched from the chip in time
    };
    bool read_event(const std::string& line, Event& event) const;
    void happens(const Event& event);

    SimulatedFlash& flash_;
    const std::string name_;
    int64_t erase_us_ = 0, program_us_ = 0;
    std::vector<Event> events_;
    size_t next_ = 0;     // the first event the receiver has not been told
    size_t fetched_ = 0;  // the first event after the latest flash operation
};

bool read_milliseconds(const std::string& text, int64_t& microseconds);
