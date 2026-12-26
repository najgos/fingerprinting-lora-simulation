// Brings the screens of the receiver to its display, an ST7789, piece by piece and only what has changed. On the board
// it has a task of its own, after radio and buttons.
#pragma once

#include <Adafruit_ST7789.h>

#include <deque>
#include <functional>
#include <mutex>
#include <vector>

#include "draw.h"
#include "hardware.h"
#include "receiver.h"

// A few rows of the screen in the memory, to be painted like a whole display.
class Band : public Adafruit_GFX {
public:
    static constexpr int ROWS = 8;

    Band() : Adafruit_GFX(SCREEN_WIDTH, SCREEN_HEIGHT) {}

    void begin_at(int top) { top_ = top; }  // only these rows are kept from now on
    int top() const { return top_; }
    uint16_t* row(int number) { return dots_ + number * SCREEN_WIDTH; }

    void drawPixel(int16_t x, int16_t y, uint16_t color) override { fillRect(x, y, 1, 1, color); }
    void drawFastVLine(int16_t x, int16_t y, int16_t height, uint16_t color) override {
        fillRect(x, y, 1, height, color);
    }
    void drawFastHLine(int16_t x, int16_t y, int16_t width, uint16_t color) override {
        fillRect(x, y, width, 1, color);
    }
    void fillRect(int16_t x, int16_t y, int16_t width, int16_t height, uint16_t color) override;
    void fillScreen(uint16_t color) override { fillRect(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT, color); }

private:
    int top_ = 0;
    uint16_t dots_[ROWS * SCREEN_WIDTH]{};
};

class ScreenPainter : public Display {
public:
    using Watcher = std::function<void(const Screen&)>;

    // `watcher`, for tests: gets every screen when it is whole, within `run`.
    ScreenPainter(Hardware& hardware, SPIClass& bus, Watcher watcher = nullptr);

    void show(const Screen& screen, uint32_t number) override;  // may come from another task, as `take_appeared`

    struct Appeared {
        uint32_t number;
        int64_t time;
    };
    bool take_appeared(Appeared& appeared);  // the next screen that has become whole

    // Paints the next piece: at most a millisecond on the bus. Only the first call takes longer, a quarter of a second
    // that the display needs to begin. The result is whether there may be more to do.
    bool run();

    // Since when a screen is to be painted or being painted, NEVER while there is none. May come from another task.
    int64_t busy_since() const;
    bool is_busy() const { return busy_since() != NEVER; }

private:
    static constexpr int BANDS = SCREEN_HEIGHT / Band::ROWS;
    static_assert(BANDS * Band::ROWS == SCREEN_HEIGHT);

    void begin();
    bool take_next();
    void paint_band();

    Hardware& hardware_;
    SPIClass& bus_;
    Adafruit_ST7789 display_;
    const Watcher watcher_;
    bool has_begun_ = false;

    mutable std::mutex lock_;  // for these four
    int64_t busy_since_ = NEVER;
    std::optional<Screen> next_;
    uint32_t next_number_ = 0;
    std::deque<Appeared> appeared_;

    Screen screen_;  // the one that is being painted
    uint32_t number_ = 0;
    Layout layout_;
    int band_ = 0;  // the next one
    Band rows_;
    std::vector<uint16_t> shown_;  // every dot of the display
};
