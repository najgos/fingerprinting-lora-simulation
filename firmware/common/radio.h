// The radio chip SX1262, in stations and receiver alike, through RadioLib. It listens without end, except while it
// sends. A chip that does not answer, or has lost its settings after a dip of its supply, is set up anew by itself.
//
// Nothing here waits longer than about 50 ms, also when the chip is dead.
#pragma once

#include <memory>
#include <optional>

#include "frame.h"
#include "hardware.h"
#include "radio_settings.h"

struct ReceivedFrame {
    int64_t end;  // when its last symbol had arrived
    bool intact;  // its checksum is right
    Signal signal;
    uint8_t size;
    uint8_t bytes[255];
};

// All calls come from one task, or under one lock.
class Radio {
public:
    explicit Radio(Hardware& hardware);
    ~Radio();

    void use(const RadioSettings& settings);  // from the next `take` on it listens with them; sets the chip up anew
    void stop();                              // neither listens nor sends, but notices when the chip does not answer

    // To be called at `wake_at()` and whenever the interrupt pin has risen: does what is due. True with a frame that
    // was received.
    bool take(ReceivedFrame& frame);
    int64_t wake_at() const;

    // How often the chip was set up, or that was tried. While this stays the same, it has listened without a gap except
    // for its own frames.
    uint32_t starts() const { return starts_; }
    bool is_listening() const { return state_ == State::listening; }
    bool is_sending() const { return state_ == State::sending; }
    // Several attempts to set it up have failed in a row. A chip that has only restarted never comes so far.
    bool does_not_answer() const { return failures_ >= FAILURES; }

    // Sends a frame whose first symbol leaves the antenna at `start`, at least 1 ms from now, and listens again after
    // it. Returns when the frame has begun. If it is too late, or the chip is not ready, nothing is sent.
    void send(int64_t start, const uint8_t* bytes, uint8_t size);

private:
    enum class State : uint8_t { off, broken, idle, listening, sending };  // `off`: before the first call
    static constexpr uint32_t FAILURES = 2;
    struct Chip;

    bool set_up();
    bool answers_after_reset();
    bool has_status();
    void go_on(bool good);  // or set it up anew
    bool listen();
    bool read(int64_t end, ReceivedFrame& frame);
    bool has_sent(int64_t end);
    bool is_well();

    Hardware& hardware_;
    std::unique_ptr<Chip> chip_;  // with the objects of RadioLib
    std::optional<RadioSettings> settings_;
    State state_ = State::off;
    int64_t due_ = 0;  // when broken: the next attempt; when sending: the end at last; otherwise the next check
    uint32_t starts_ = 0;
    uint32_t failures_ = 0;  // attempts to set it up, since the last one that was good

    uint8_t next_place_ = 0;  // in the buffer of the chip, for the next frame it receives

    // From the command to the first symbol. The end of each frame that was sent corrects it.
    int64_t delay_;
    bool is_delay_known_ = false;
    int64_t launched_ = 0;  // when the command for the present frame was given
};
