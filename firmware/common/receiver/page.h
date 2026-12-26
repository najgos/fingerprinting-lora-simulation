// What the pages of the receiver have in common: a screen together with what its buttons do.
#pragma once

#include "buttons.h"
#include "measurements.h"
#include "screen.h"

// What a press does. It holds everything the person saw that matters for it, because the receiver may come to a press
// later, when the screen shows something else.
struct Action {
    enum Kind : uint8_t {
        nothing,
        step_up,      // in the list of the page
        step_down,
        choose,       // line `number` of the list
        close,        // the message: `number` as `View::message`
        leave,        // to the main menu, before the scan or walk has begun
        other_files,
        begin,        // the scan or walk
        more,
        measure,      // `measurement`; counts on every page
        checkpoint,   // `number` is reached; counts on every page
        leaving,      // checkpoint `number`; counts on every page
        open_menu,    // of a scan: for `measurement`, node 0 for none
        show_again,   // `measurement`, to repeat it
        go_on,
        finish
    };
    Kind kind = nothing;
    uint32_t page = 0;    // it counts only as long as this page is open, see `ScreenKeeper::new_page`
    uint32_t number = 0;
    Measurement measurement{};
};

struct View {
    Screen screen;
    Action actions[BUTTONS];
    uint32_t message = 0;  // which message it is, 0 for none: in its first second no press counts

    void button(Button button, std::string text, const Action& action) {
        screen.buttons[static_cast<uint8_t>(button)] = std::move(text);
        actions[static_cast<uint8_t>(button)] = action;
    }
    void no_button(Button button) { this->button(button, "-", {}); }
    void no_buttons() {
        for (const Button button : {Button::up, Button::middle, Button::down}) no_button(button);
    }
};

// A list from which the person chooses.
class List {
public:
    static constexpr uint32_t ROWS = 6;  // of a longer list only a part is shown

    List() = default;
    explicit List(std::vector<std::string> lines, uint32_t chosen = 0) : lines_(std::move(lines)), chosen_(chosen) {}

    void step(int64_t lines);  // stops at the ends
    uint32_t size() const { return lines_.size(); }

    void show(View& view, uint32_t page) const;  // with its three buttons

private:
    std::vector<std::string> lines_;
    uint32_t chosen_ = 0;
};

// Something the person has to know. It covers the page that comes after it.
struct Message {
    std::string title;
    std::vector<Text> texts;
    bool is_about_disk = false;  // the USB disk: a new disk makes it pointless
    bool is_centred = true;
};

Message memory_failed(const std::string& title);  // the flash could not be read or written
Message radio_failed();
Message memory_full(const std::string& title);    // no room for a measurement or walk
// No number is left for a new recording. `start` of its name: `scan-` or `walk-`.
Message no_new_file(const std::string& title, const std::string& start);

// What a part of the receiver needs from the whole.
class ScreenKeeper {
public:
    virtual ~ScreenKeeper() = default;

    virtual uint32_t new_page() = 0;           // a number for a page that opens now
    virtual void show_now() = 0;               // instead of later: work with the flash follows, which takes long
    virtual void tell(const Message& message) = 0;  // after those that wait
    virtual void drop_disk_messages() = 0;     // those that still wait
};

enum class Exit : uint8_t { none, main_menu, other_files };  // how the person, or an error, has left a scan or walk
