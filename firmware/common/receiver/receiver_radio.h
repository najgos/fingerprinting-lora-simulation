// The radio of the receiver: it listens, and keeps the frames until the receiver takes them. On the board it has a task
// of its own, before all others, so that nothing but the erasing of the flash holds it up.
#pragma once

#include <deque>
#include <mutex>
#include <optional>

#include "radio.h"

struct HeardFrame {
    int64_t end;  // when it was completely received
    bool intact;  // its checksum is right
    Signal signal;
    uint8_t size;
    uint8_t bytes[FRAME_BYTES];  // the first ones: the others say nothing
};

// Several tasks may call it.
class ReceiverRadio {
public:
    explicit ReceiverRadio(Hardware& hardware) : radio_(hardware) {}

    // From now on, unless it does so already. Without settings it stops, but still notices when the chip does not
    // answer. Frames that were not taken stay: the receiver knows by their time whether they are still of use.
    void listen(const std::optional<RadioSettings>& settings);

    void run();  // fetches the frames from the chip. To be called at `wake_at()` and when the interrupt pin has risen
    int64_t wake_at() const;

    bool does_not_answer() const;  // the chip, see `Radio`

    bool take(HeardFrame& frame);  // the oldest one; false when there is none

private:
    static constexpr size_t MOST = 256;  // frames. The shortest period brings them in 13 s

    mutable std::mutex lock_;  // for everything here
    Radio radio_;
    bool has_begun_ = false;
    std::optional<RadioSettings> settings_;
    std::deque<HeardFrame> frames_;
};
