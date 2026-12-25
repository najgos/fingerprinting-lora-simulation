// What the receiver shows, as data. The text form for the tests and the drawing are both made from it, so they cannot
// disagree.
#pragma once

#include <optional>
#include <string>
#include <vector>

#include "frame.h"
#include "text.h"

enum class Tone : uint8_t { plain, quiet, good, attention, bad };

enum class Form : uint8_t {
    normal,
    large,    // a headline, at most 13 characters
    value,    // a label with its number, which is drawn larger: `node 51`
    line,     // of a list
    chosen,   // the line of the list on which the person stands
    station,  // its number, drawn in a square, and its signal: `1 -71`
    time,     // of a walk, in the top line
};

struct Text {
    std::string text;
    Tone tone = Tone::plain;
    Form form = Form::normal;
    bool is_beside = false;  // in the same row as the text before it, on the right
};

// The area of the site, seen from above, with y upwards.
struct SitePicture {
    Point area;  // width and height
    Point stations[STATIONS];
    Point dot;       // the node, or the position
    uint8_t facing;  // the direction in which the person has to face, 1 to 4, or 0 for no arrow
};

// Every colour and everything in the picture follows from the texts: two screens with the same text form are the same.
struct Screen {
    static constexpr size_t CHARACTERS = 19;  // of a normal text, or of a line, in one row

    std::string title;
    uint16_t battery = 0;  // mV of the receiver, shown beside the title
    std::vector<Text> texts;  // from top to bottom, and from left to right
    std::string buttons[3];   // what up, middle and down do now, `-` for nothing
    std::optional<SitePicture> picture;

    void add(std::string text, Tone tone = Tone::plain, Form form = Form::normal) {
        texts.push_back({std::move(text), tone, form});
    }
    void add_beside(std::string text, Tone tone = Tone::plain, Form form = Form::normal) {
        texts.push_back({std::move(text), tone, form, true});
    }
    void add_place(const Point& place);  // `x 20.0` and `y 10.1`, to 0.1 m
    void add_long(const std::string& text, Tone tone = Tone::plain);  // in as many rows as it needs
};

// All texts with `|` between them: the title, the voltage, the others, the buttons. A chosen line stands in brackets.
std::string text_form(const Screen& screen);

std::string voltage(uint32_t millivolts);  // `3.90V`, rounded down: a weak battery never looks like a good one

// The name of a file for the screen: at most 18 characters, a longer one shortened in the middle, and `?` for
// characters that are not ASCII.
std::string shown_name(const std::string& name);

// The same for the files of one list, so that no two of them look the same: names that would are cut where they begin
// to differ, and numbered when that does not tell them apart.
std::vector<std::string> shown_names(const std::vector<std::string>& names);
