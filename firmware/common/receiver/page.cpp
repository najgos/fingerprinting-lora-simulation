#include "page.h"

#include <algorithm>

#include "recording.h"

void List::step(int64_t lines) {
    chosen_ = std::clamp<int64_t>(chosen_ + lines, 0, lines_.size() - 1);
}

void List::show(View& view, uint32_t page) const {
    const uint32_t before = std::min<uint32_t>(chosen_, ROWS / 2);
    const uint32_t first = std::min<uint32_t>(chosen_ - before, std::max<uint32_t>(size(), ROWS) - ROWS);
    for (uint32_t i = first; i < std::min<uint32_t>(size(), first + ROWS); i++) {
        view.screen.add(lines_[i], Tone::plain, i == chosen_ ? Form::chosen : Form::line);
    }
    view.button(Button::up, "up", {Action::step_up, page});
    view.button(Button::middle, "choose", {Action::choose, page, chosen_});
    view.button(Button::down, "down", {Action::step_down, page});
}

Message memory_failed(const std::string& title) {
    return {title, {{"MEMORY FAILED", Tone::bad, Form::large}, {"switch the receiver"}, {"off and on again"}}};
}

Message radio_failed() {
    return {"RADIO", {{"RADIO FAILED", Tone::bad, Form::large}, {"switch the receiver"}, {"off and on again"}}};
}

Message memory_full(const std::string& title) {
    return {title, {{"MEMORY FULL", Tone::bad, Form::large}, {"make room on the"}, {"computer: delete"},
                    {"files not needed"}}};
}

Message no_new_file(const std::string& title, const std::string& start) {
    return {title, {{"NO NEW FILE", Tone::bad, Form::large}, {"rename the file"},
                    {start + std::to_string(HIGHEST_NUMBER) + ".csv", Tone::attention}, {"on the computer"}}};
}
