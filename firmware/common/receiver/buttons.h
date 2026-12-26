// The three buttons of the receiver, from the levels of their pins.
#pragma once

#include <cstdint>

#include "cycle_clock.h"

enum class Button : uint8_t { up, middle, down };
constexpr uint8_t BUTTONS = 3;

// A press begins with the first contact after the pin was high for 20 ms, and is told at that contact: the bouncing
// that follows changes nothing, and nothing waits for its end. A button that is held at power-up counts only after it
// was let go.
//
// Never reads a clock. Every time is in microseconds since power-up. The calls come in the order of their times.
class Buttons {
public:
    // The pin has changed: it is low while the button is pressed. The result is whether a press begins now.
    bool changed(Button button, bool is_low, int64_t time);

    // The press that has just begun is a step in a list: as long as the button is held, more of them follow, first
    // after 500 ms, then faster and faster. Any other press ends that.
    void repeat();
    void stop();

    int64_t wake_at() const;    // when the next steps are due
    uint32_t run(int64_t now);  // so many are due now

private:
    struct Pin {
        bool is_low = false;
        int64_t since = 0;
    };

    Pin pins_[BUTTONS];
    Pin* pressed_ = nullptr;  // the latest one
    int64_t press_ = 0;       // when it was pressed
    bool repeats_ = false;
    int64_t next_ = 0;               // when the next steps are due
    uint32_t times_ = 0;             // that there were steps
    uint32_t speed_ = 0, rest_ = 0;  // in parts of a step
};
