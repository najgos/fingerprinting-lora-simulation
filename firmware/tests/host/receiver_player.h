// Plays a receiver: fake radio, buttons, its clock, and the time the flash takes.
#pragma once

#include <istream>
#include <string>
#include <vector>

#include "device_clock.h"
#include "recording.h"
#include "simulated_flash.h"

// What the commands `scan`, `walk` and `receiver` have in common, see "Interface" in .autopilot/DECISIONS.md. Exists
// before the flash is mounted, because the first flash operations can come from there. For tests there is one more
// event, `break`: from then on the flash cannot be read or written.
//
// Usually all events are read before the first one is played. A live player reads an event only when it has done
// everything that comes before it, so whoever sends them can look at the answers in between.
class ReceiverPlayer : public FlashTimer {
public:
    // The result is what is wrong, or empty.
    std::string read(const std::vector<std::string>& options, std::istream& events);

    void before(FlashOperation operation) override;

protected:
    ReceiverPlayer(SimulatedFlash& flash, std::string name, bool is_live = false)
        : flash_(flash), name_(std::move(name)), is_live_(is_live) {}

    virtual bool read_option(const std::string&, const std::string&) { return false; }
    virtual bool is_command(const std::string& text) const = 0;  // of the person
    virtual bool is_last(const std::string& command) const { return command == "off"; }  // later events do not count

    // The logic. All times but `now_` are those of the receiver's own clock.
    virtual void received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) = 0;
    virtual void press(int64_t now, const std::string& command) = 0;
    virtual int64_t wake_at() const = 0;
    virtual void run(int64_t now) = 0;

    // A question gets its answer also while the chip stands still.
    virtual bool is_question(const std::string&) const { return false; }
    virtual void answer(int64_t, const std::string&) {}

    // Up to the last event and what is due then. With `to_the_end` also what comes later by itself. After the last
    // event of a live player the power goes off.
    void play_events(bool to_the_end = false);
    bool is_off() const { return is_off_; }
    void stop(const std::string& problem);                   // no more events are played
    const std::string& problem() const { return problem_; }  // with an event of a live player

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
        bool is_done = false;  // answered, or a frame that was not fetched from the chip in time
    };
    bool read_event(const std::string& line, Event& event) const;
    bool read_line();  // the next event; false after the last one, or when it is wrong
    bool read_live();
    void switch_off();
    void happens(const Event& event);

    SimulatedFlash& flash_;
    const std::string name_;
    const bool is_live_;
    int64_t erase_us_ = 0, program_us_ = 0;
    std::istream* input_ = nullptr;
    int64_t latest_ = 0;  // the time of the last event read
    std::string problem_;
    bool is_stopped_ = false;
    bool is_off_ = false;  // the last event of a live player was read, and the time has come to it
    std::vector<Event> events_;
    size_t next_ = 0;     // the first event the receiver has not been told
    size_t fetched_ = 0;  // the first event after the latest flash operation
};

bool read_milliseconds(const std::string& text, int64_t& microseconds);
