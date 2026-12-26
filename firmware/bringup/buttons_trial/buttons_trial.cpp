#include "buttons_trial.h"

#include <algorithm>
#include <iterator>

#include "pins.h"
#include "receiver/screen.h"

namespace {

constexpr struct {
    const char* name;
    int pin;
    const char* place;
} BUTTON[] = {{"up", pins::BUTTON_UP, "D1"}, {"middle", pins::BUTTON_MIDDLE, "D2"}, {"down", pins::BUTTON_DOWN, "D3"}};
static_assert(std::size(BUTTON) == BUTTONS);

constexpr int64_t QUIET_US = 20'000;       // a button that is up for so long was let go, as for the receiver
constexpr int64_t HELD_US = 2'000'000;     // after the start: then nobody only happens to press it
constexpr int64_t VOLTAGE_US = 5'000'000;  // between two lines about the battery

const std::string WORDS = trial_words("");

}  // namespace

ButtonsTrial::ButtonsTrial(Hardware& hardware, TrialText& text) : hardware_(hardware), text_(text) {
    say("trial of the buttons. Press up (D1), middle (D2) and down (D3) once each: the green light is lit while a "
        "button is pressed. " + WORDS);
    say("a press that no line tells made no contact. RESULT: ok comes once all three were pressed and let go");
    say("a clean press has 2 changes, and each bounce of the contact adds 2. The line battery is the voltage of the "
        "cell, to be compared with a multimeter");
}

void ButtonsTrial::say(const std::string& line) {
    text_.say(hardware_.now(), line);
}

void ButtonsTrial::obey(const std::string& word) {
    say("not possible: " + word + ". " + WORDS);
}

void ButtonsTrial::run() {
    if (!has_begun_) begin();
    const int64_t now = hardware_.now();
    PinChange change;
    while (hardware_.take_change(change)) {
        for (size_t i = 0; i < BUTTONS; i++) {
            if (BUTTON[i].pin == change.pin) changed(i, !change.is_high, change.time);
        }
    }
    for (size_t i = 0; i < BUTTONS; i++) settle(i, now);
    // At once, not by the steps of a `Light`: those could miss a short press.
    hardware_.write(pins::LIGHT, std::any_of(std::begin(pins_), std::end(pins_), [](const Pin& pin) {
        return pin.state == State::pressed;
    }));
    if (now >= measure_at_) measure_battery(now);
}

int64_t ButtonsTrial::wake_at() const {
    int64_t wake = measure_at_;
    for (const Pin& pin : pins_) {
        if (pin.state == State::free) continue;
        if (!pin.is_low) wake = std::min(wake, pin.since + QUIET_US);
        else if (pin.state == State::held && !pin.is_told) wake = std::min(wake, HELD_US);
    }
    return wake;
}

// The interrupts wake the task that calls `watch_changes`.
void ButtonsTrial::begin() {
    has_begun_ = true;
    hardware_.make_output(pins::LIGHT, false);
    for (size_t i = 0; i < BUTTONS; i++) {
        hardware_.make_input(BUTTON[i].pin, true);
        hardware_.watch_changes(BUTTON[i].pin);
        if (hardware_.read(BUTTON[i].pin)) continue;
        pins_[i].state = State::held;
        pins_[i].is_low = true;
    }
}

// Two changes in a row can have the same level: then the contact was faster than the interrupt.
void ButtonsTrial::changed(size_t button, bool is_low, int64_t time) {
    settle(button, time);
    Pin& pin = pins_[button];
    pin.is_low = is_low;
    pin.since = time;
    if (pin.state == State::free && is_low) {
        pin.state = State::pressed;
        pin.press = time;
        pin.changes = 0;
        say(std::string(BUTTON[button].name) + " pressed");
    }
    if (pin.state == State::pressed) pin.changes++;
}

// What has become certain by `now`, because nothing has changed since.
void ButtonsTrial::settle(size_t button, int64_t now) {
    Pin& pin = pins_[button];
    if (pin.state == State::free) return;
    if (!pin.is_low) {
        if (now - pin.since >= QUIET_US) let_go(button);
    } else if (pin.state == State::held && !pin.is_told && now >= HELD_US) {
        pin.is_told = true;
        const std::string name = BUTTON[button].name;
        say(name + " is held down since the start");
        say(name + ": if nobody presses it, look for a contact between " + BUTTON[button].place +
            " and ground, or a broken button. It counts only after it was let go");
    }
}

void ButtonsTrial::let_go(size_t button) {
    Pin& pin = pins_[button];
    const std::string name = BUTTON[button].name;
    const bool was_held = pin.state == State::held;
    pin.state = State::free;
    if (was_held) {
        if (pin.is_told) say(name + " was let go. From now on it counts");
        return;
    }
    say(name + " released after " + std::to_string((pin.since - pin.press + 500) / 1000) + " ms, " +
        std::to_string(pin.changes) + " changes");
    pin.is_good = true;
    if (is_over_ || !std::all_of(std::begin(pins_), std::end(pins_), [](const Pin& each) { return each.is_good; })) {
        return;
    }
    is_over_ = true;
    say("RESULT: ok");
}

// Every change that `Battery` lets through is told, so that none of 0.02 V is missed.
void ButtonsTrial::measure_battery(int64_t now) {
    measure_at_ = now + Battery::EVERY_US;
    battery_.add(2 * hardware_.millivolts(pins::BATTERY));
    const uint16_t millivolts = battery_.millivolts();
    if (!battery_.is_steady() || told_ == millivolts || (told_ && now - told_at_ < VOLTAGE_US)) return;
    told_ = millivolts;
    told_at_ = now;
    std::string text = voltage(millivolts);
    text.insert(text.size() - 1, " ");
    say("battery " + text);
}
