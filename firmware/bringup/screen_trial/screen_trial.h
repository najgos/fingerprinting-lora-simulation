// The trial of the screen, without the hardware: six pictures for the eyes of a person, again and again. The display
// cannot answer, so the text tells what should be there. A word turns the picture, to find the way up for the receiver.
#pragma once

#include "hardware.h"
#include "pins.h"
#include "receiver/panel.h"
#include "trial_text.h"

// All calls come under one lock, and `run` from one task.
class ScreenTrial {
public:
    ScreenTrial(Hardware& hardware, SPIClass& bus, TrialText& text);

    void obey(const std::string& word);
    void run();  // to be called at `wake_at()` and after each word. Draws one picture, in less than 0.1 s
    int64_t wake_at() const { return next_at_; }

private:
    void say(const std::string& line);

    Hardware& hardware_;
    TrialText& text_;
    Panel panel_;
    bool has_begun_ = false;
    int rotation_ = SCREEN_ROTATION;
    size_t next_ = 0;  // the picture, from 0
    bool is_described_ = false;  // each one, since the start or the latest rotation
    int64_t next_at_ = NOW;
};
