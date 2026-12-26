#include "screen_trial.h"

#include <iterator>

#include "receiver/layout.h"
#include "text.h"

namespace {

constexpr int64_t PICTURE_US = 5'000'000;  // so long each one stays

constexpr uint16_t BLACK = 0x0000, WHITE = 0xFFFF, RED = 0xF800, GREEN = 0x07E0, BLUE = 0x001F, YELLOW = 0xFFE0;

// In the middle between the two columns in the middle, so each of its rows has an even number of dots.
void draw_arrow(Adafruit_GFX& display) {
    constexpr int TOP = 65, HEAD_ROWS = 30, SHAFT_ROWS = 40, SHAFT_WIDTH = 20;
    constexpr int MIDDLE = SCREEN_WIDTH / 2;
    for (int i = 0; i < HEAD_ROWS; i++) display.drawFastHLine(MIDDLE - 1 - i, TOP + i, 2 * (i + 1), WHITE);
    display.fillRect(MIDDLE - SHAFT_WIDTH / 2, TOP + HEAD_ROWS, SHAFT_WIDTH, SHAFT_ROWS, WHITE);
}

void draw_edges(Adafruit_GFX& display) {
    constexpr int SIZE = 40, NEAR = 10, FAR_X = SCREEN_WIDTH - NEAR - SIZE, FAR_Y = SCREEN_HEIGHT - NEAR - SIZE;
    display.fillScreen(BLACK);
    display.drawRect(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT, WHITE);
    display.fillRect(NEAR, NEAR, SIZE, SIZE, RED);
    display.fillRect(FAR_X, NEAR, SIZE, SIZE, GREEN);
    display.fillRect(NEAR, FAR_Y, SIZE, SIZE, BLUE);
    display.fillRect(FAR_X, FAR_Y, SIZE, SIZE, YELLOW);
    draw_arrow(display);
    display.setTextColor(WHITE);
    display.setTextSize(3);
    display.setCursor(103, 148);
    display.print("up");
}

void draw_dots(Adafruit_SPITFT& display) {
    uint16_t rows[2][SCREEN_WIDTH];
    for (int x = 0; x < SCREEN_WIDTH; x++) {
        rows[0][x] = x % 2 == 0 ? WHITE : BLACK;
        rows[1][x] = x % 2 == 0 ? BLACK : WHITE;
    }
    display.startWrite();
    display.setAddrWindow(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT);
    for (int y = 0; y < SCREEN_HEIGHT; y++) display.writePixels(rows[y % 2], SCREEN_WIDTH);
    display.endWrite();
}

constexpr struct {
    const char* name;
    void (*draw)(Adafruit_SPITFT& display);
    const char* to_be_seen;
} PICTURES[] = {
    {"edges", [](Adafruit_SPITFT& display) { draw_edges(display); },
     "a white line all around at the outermost dots, a red square at the upper left, green at the upper right, blue at "
     "the lower left, yellow at the lower right, and an arrow that points up. If it does not, turn the picture with "
     "the words rotation 0 to rotation 3"},
    {"red", [](Adafruit_SPITFT& display) { display.fillScreen(RED); }, "the whole screen red"},
    {"green", [](Adafruit_SPITFT& display) { display.fillScreen(GREEN); }, "the whole screen green"},
    {"blue", [](Adafruit_SPITFT& display) { display.fillScreen(BLUE); }, "the whole screen blue"},
    {"white", [](Adafruit_SPITFT& display) { display.fillScreen(WHITE); }, "the whole screen white"},
    {"dots", draw_dots, "every second dot white, like a fine chessboard: an even grey without stripes"},
};

const std::string WORDS = trial_words("rotation 0 to rotation 3 (turns the picture)");

}  // namespace

ScreenTrial::ScreenTrial(Hardware& hardware, SPIClass& bus, TrialText& text)
    : hardware_(hardware), text_(text), panel_(hardware, bus) {
    say("trial of the screen: six pictures, again and again. " + WORDS);
    say("the display cannot answer. The lines about the pictures come also when it is broken or not connected, so "
        "compare them with what you see");
}

void ScreenTrial::say(const std::string& line) {
    text_.say(hardware_.now(), line);
}

void ScreenTrial::obey(const std::string& word) {
    const std::string begin = "rotation ";
    uint32_t turns = 0;
    if (word.rfind(begin, 0) != 0 || !read_number(word.substr(begin.size()), turns) || turns > 3) {
        return say("not possible: " + word + ". " + WORDS);
    }
    rotation_ = turns;
    next_ = 0;
    next_at_ = NOW;
    is_described_ = false;
    const std::string number = std::to_string(turns);
    say("rotation " + number + ": " +
        (turns == 0 ? "the picture is not turned"
                    : "the picture is turned by " + std::to_string(90 * turns) + " degrees to the right") +
        ". If the arrow points up now, " +
        (rotation_ == SCREEN_ROTATION ? "the receiver is right as it is: SCREEN_ROTATION in firmware/common/pins.h is "
                                      : "SCREEN_ROTATION in firmware/common/pins.h has to be ") + number);
}

void ScreenTrial::run() {
    if (!has_begun_) panel_.start();
    has_begun_ = true;
    const int64_t start = hardware_.now();
    if (start < next_at_) return;
    const auto& picture = PICTURES[next_];
    panel_.setRotation(rotation_);
    picture.draw(panel_);
    const int64_t end = hardware_.now();
    next_++;
    say("picture " + std::to_string(next_) + " " + picture.name + ", " + std::to_string((end - start + 500) / 1000) +
        " ms");
    if (!is_described_) say(std::string("to be seen now: ") + picture.to_be_seen);
    if (next_ == std::size(PICTURES)) {
        next_ = 0;
        is_described_ = true;
    }
    next_at_ = end + PICTURE_US;
}
