// Where everything of a screen goes, in pixels. It knows no display and uses no flash: `draw` paints it, and the tests
// read it. Everything lies whole on the screen, and no text on another one.
#pragma once

#include "screen.h"

constexpr int SCREEN_WIDTH = 240, SCREEN_HEIGHT = 240;  // the only place that knows the size of the display

using Color = uint16_t;  // as the display takes it: 5 bits red, 6 green, 5 blue

struct Pixel {
    int x, y;
};

struct Box {
    int x0, y0, x1, y1;  // with its edges
};

struct PlacedText {
    Pixel at;      // its upper left corner
    uint8_t size;  // as for `setTextSize`: a character is 6 x 8 pixels, times this
    Color color, background;
    std::string text;

    Box box() const;
};

struct PlacedBox {
    Box box;
    Color color;
    bool is_filled = true;
};

struct PlacedMark {  // a station or a checkpoint
    Pixel at;
    Color color;
    uint8_t reach;  // so many pixels to every side
};

struct PlacedWay {  // from one checkpoint to the next
    Pixel from, to;
    Color color;
};

struct PlacedSite {  // all of it lies in the frame
    Box frame;  // the part of the screen it takes
    Box area;   // where the corners of the area lie
    std::vector<PlacedMark> marks;
    std::vector<PlacedWay> ways;
    std::vector<PlacedText> numbers;  // of the stations or of the next checkpoint, beside their marks
    Pixel dot;
    Color dot_color;  // nothing else in the frame has it
    uint8_t facing;   // where the arrow points: 1 right, 2 up, 3 left, 4 down, 0 for no arrow
};

struct Layout {
    static constexpr int DOT_REACH = 4;
    static constexpr int ARROW_BEGIN = 5, ARROW_END = 20, ARROW_REACH = 4;  // from the middle of the dot
    static constexpr Color ARROW = 0xFE80;  // yellow

    std::vector<PlacedBox> boxes;   // under all others, later ones over earlier ones
    std::optional<PlacedSite> site;
    std::vector<PlacedText> texts;
    Pixel signs[3];                 // the middles of the signs of the buttons up, middle and down
    Color sign_colors[3];
};

Layout lay_out(const Screen& screen);
