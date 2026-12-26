// The trial of the three buttons and of the battery voltage, without the hardware. It names each button, tells how long
// it was pressed and how often its contact bounced. The green light is lit while a button is pressed.
#pragma once

#include <optional>

#include "battery.h"
#include "hardware.h"
#include "receiver/buttons.h"
#include "trial_text.h"

// `run` comes from one task, which the changes of the buttons wake. `obey` may come from another one.
class ButtonsTrial {
public:
    ButtonsTrial(Hardware& hardware, TrialText& text);

    void obey(const std::string& word);
    void run();  // to be called at `wake_at()` and whenever a button has changed
    int64_t wake_at() const;

private:
    enum class State : uint8_t { free, pressed, held };  // `held`: down since the start, that is no press

    struct Pin {
        State state = State::free;
        bool is_low = false;
        int64_t since = 0;     // its latest change
        int64_t press = 0;     // the first contact
        int changes = 0;       // during the press
        bool is_told = false;  // that it is held
        bool is_good = false;  // it was pressed and let go
    };

    void say(const std::string& line);
    void begin();
    void changed(size_t button, bool is_low, int64_t time);
    void settle(size_t button, int64_t now);
    void let_go(size_t button);
    void measure_battery(int64_t now);

    Hardware& hardware_;
    TrialText& text_;
    bool has_begun_ = false;
    Pin pins_[BUTTONS];
    bool is_over_ = false;  // the result is told

    Battery battery_;
    int64_t measure_at_ = 0;
    std::optional<uint16_t> told_;  // the voltage
    int64_t told_at_ = 0;
};
