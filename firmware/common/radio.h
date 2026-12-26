// The radio chip SX1262, in stations and receiver alike, through RadioLib. It listens without end, except while it
// sends. A chip that does not answer, whose oscillator stands still, that does not tell the end of a frame it has to
// send, or has lost its settings after a dip of its supply, is set up anew by itself.
//
// Nothing here waits longer than about 50 ms, also when the chip is dead.
#pragma once

#include <memory>
#include <optional>

#include "frame.h"
#include "hardware.h"
#include "pins.h"
#include "radio_settings.h"

struct ReceivedFrame {
    int64_t end;  // when its last symbol had arrived
    bool intact;  // its checksum is right
    Signal signal;
    uint8_t size;
    uint8_t bytes[255];
};

// Why the chip could not be set up.
enum class RadioFault : uint8_t {
    none,
    no_answer,
    no_clock,  // it answers, but its oscillator does not run
    other,     // it does not take all of its settings
};

// All calls come from one task, or under one lock.
class Radio {
public:
    explicit Radio(Hardware& hardware);
    ~Radio();

    // From the next `take` on it listens with these settings; sets the chip up anew. Only trials take another supply.
    void use(const RadioSettings& settings, float clock_supply = CLOCK_SUPPLY);
    // Neither listens nor sends, but notices when the chip does not answer. Its oscillator is not looked at then.
    void stop();

    // To be called at `wake_at()` and whenever the interrupt pin has risen: does what is due. True with a frame that
    // was received.
    bool take(ReceivedFrame& frame);
    int64_t wake_at() const;

    // How often the chip was set up, or that was tried. While this stays the same, it has listened without a gap except
    // for its own frames.
    uint32_t starts() const { return starts_; }
    bool is_listening() const { return state_ == State::listening; }
    bool is_sending() const { return state_ == State::sending; }
    // Several attempts to set it up have failed in a row, or it has not told the end of several frames in a row. A chip
    // that restarts now and then never comes so far.
    bool has_failed() const { return failures_ >= FAILURES || lost_ends_ >= LOST_ENDS; }

    // For the trials.
    RadioFault fault() const { return fault_; }        // of the latest attempt to set the chip up
    int64_t send_delay() const { return delay_; }      // from the command to the first symbol, as learned so far
    int64_t sent_until() const { return sent_until_; }  // the end of the latest own frame, NEVER if it was not told

    // Sends a frame whose first symbol leaves the antenna at `start`, at least 1 ms from now, and listens again after
    // it. Returns when the frame has begun. If it is too late, or the chip is not ready, nothing is sent.
    void send(int64_t start, const uint8_t* bytes, uint8_t size);

private:
    enum class State : uint8_t { off, broken, idle, listening, sending };  // `off`: before the first call
    static constexpr uint32_t FAILURES = 2;
    static constexpr uint32_t LOST_ENDS = 3;  // a station needs at most three periods for each
    struct Chip;

    bool set_up();
    bool answers_after_reset();
    RadioFault find_fault();
    bool has_status();
    void go_on(bool good);  // or set it up anew
    bool listen();
    bool has_clock();
    bool read(int64_t end, ReceivedFrame& frame);
    bool has_sent(int64_t end);  // the pin has risen then
    bool is_well();

    Hardware& hardware_;
    std::unique_ptr<Chip> chip_;  // with the objects of RadioLib
    std::optional<RadioSettings> settings_;
    float clock_supply_ = CLOCK_SUPPLY;
    State state_ = State::off;
    int64_t due_ = 0;  // when broken: the next attempt; when sending: the end at last; otherwise the next check
    uint32_t starts_ = 0;
    RadioFault fault_ = RadioFault::none;
    uint32_t failures_ = 0;   // attempts to set it up, since the last one that was good
    uint32_t lost_ends_ = 0;  // frames, since the last one whose end the chip has told

    uint8_t next_place_ = 0;  // in the buffer of the chip, for the next frame it receives

    // From the command to the first symbol. The end of each frame that was sent corrects it.
    int64_t delay_;
    bool is_delay_known_ = false;
    int64_t launched_ = 0;  // when the command for the present frame was given
    int64_t sent_until_ = NEVER;
};
