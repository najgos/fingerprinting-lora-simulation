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
    large,       // a headline, at most 13 characters
    value,       // a label and below it its number, as large as there is room: `node 51`
    side_value,  // the same with the number beside the label, a little larger
    line,        // of a list
    chosen,      // the line of the list on which the person stands
    station,     // its number, drawn in a square, and its signal: `1 -71`. They stand at the bottom
    progress,    // `3 of 5`, below a bar that shows the same. There is always room for another row below it
    time,        // of a walk, in the top line when it has room there
};

// Several texts in a row that are not `whole` stand in two columns, each from the top downwards. A picture of the site
// takes the place of the column that has no text.
enum class Column : uint8_t { whole, left, right };

struct Text {
    std::string text;
    Tone tone = Tone::plain;
    Form form = Form::normal;
    bool is_beside = false;  // in the same row as the text before it, on the right, if there is room
    Column column = Column::whole;
};

// The area of the site, seen from above, with y upwards.
struct SitePicture {
    Point area;  // width and height
    Point stations[STATIONS];
    Point dot;       // the node, or the position
    uint8_t facing;  // the direction in which the person has to face, 1 to 4, or 0 for no arrow

    // The checkpoints around the next one, which may lie outside the area. Where there are none, the picture shows the
    // numbers of the stations instead.
    static constexpr uint8_t CHECKPOINTS_AROUND = 2;
    Point checkpoints[2 * CHECKPOINTS_AROUND + 1]{};
    uint8_t shown_checkpoints = 0;
    uint8_t next = 0;  // which of them is the next one, from 0
    uint32_t next_number = 0;
};

// Every colour and everything in the picture follows from the texts: two screens with the same text form are the same.
struct Screen {
    static constexpr size_t CHARACTERS = 19;  // of a normal text or a line at most; buttons and titles have one less

    std::string title;
    uint16_t battery = 0;  // mV of the receiver, shown beside the title
    std::vector<Text> texts;  // from top to bottom, and from left to right
    std::string buttons[3];   // what up, middle and down do now, `-` for nothing
    std::optional<SitePicture> picture;
    bool is_centred = false;  // the texts, unless they stand in columns
    uint8_t spare_rows = 0;   // for texts that come for a moment: the others do not move then

    void add(std::string text, Tone tone = Tone::plain, Form form = Form::normal) {
        texts.push_back({std::move(text), tone, form});
    }
    void add_beside(std::string text, Tone tone = Tone::plain, Form form = Form::normal) {
        texts.push_back({std::move(text), tone, form, true});
    }
    void add_in(Column column, std::string text, Tone tone = Tone::plain, Form form = Form::normal) {
        texts.push_back({std::move(text), tone, form, false, column});
    }
    // `x 20.0` and `y 10.1`, to 0.1 m: beside each other, or below each other in a column.
    void add_place(const Point& place, Tone tone = Tone::plain, Column column = Column::whole);
    void add_long(const std::string& text, Tone tone = Tone::plain);  // in as many rows as it needs
};

// All texts with `|` between them: the title, the voltage, the others, the buttons. A chosen line stands in brackets.
std::string text_form(const Screen& screen);

std::string volts(uint32_t millivolts);    // `3.90`, rounded down: a weak battery never looks like a good one
std::string voltage(uint32_t millivolts);  // `3.90V`

// The name of a file for the screen: at most 18 characters, a longer one shortened in the middle, and `?` for
// characters that are not ASCII.
std::string shown_name(const std::string& name);

// The same for the files of one list, so that no two of its lines look the same, whatever the names are. `others`: the
// lines of the list that are no files. Names that would look the same are cut where they begin to differ, if need be
// in two places, and numbered when that does not tell them apart. A name that can be shown whole stays as it is.
std::vector<std::string> shown_names(const std::vector<std::string>& names,
                                     const std::vector<std::string>& others = {});
