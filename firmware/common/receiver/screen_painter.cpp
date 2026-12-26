#include "screen_painter.h"

#include <algorithm>

#include "pins.h"

namespace {

constexpr uint32_t BUS_HERTZ = 40'000'000;
constexpr int NO_PIN = -1;
static_assert(SCREEN_ROTATION >= 0 && SCREEN_ROTATION <= 3);

// Of the reset of the display, by its data sheet: how long the pin must be low, and the wait before the first command.
constexpr int64_t RESET_US = 20, AFTER_RESET_US = 5'000;

}  // namespace

void Band::fillRect(int16_t x, int16_t y, int16_t width, int16_t height, uint16_t color) {
    const int x0 = std::max<int>(x, 0), x1 = std::min<int>(x + width, SCREEN_WIDTH);
    const int y0 = std::max<int>(y - top_, 0), y1 = std::min<int>(y + height - top_, ROWS);
    if (x0 >= x1) return;
    for (int at = y0; at < y1; at++) std::fill(row(at) + x0, row(at) + x1, color);
}

// The library would hold up the first screen for 400 ms with a reset of its own, so it does not get the pin.
ScreenPainter::ScreenPainter(Hardware& hardware, SPIClass& bus, Watcher watcher)
    : hardware_(hardware), bus_(bus), display_(&bus, NO_PIN, pins::SCREEN_DC, NO_PIN),
      watcher_(std::move(watcher)), shown_(SCREEN_WIDTH * SCREEN_HEIGHT, 0) {}

void ScreenPainter::show(const Screen& screen, uint32_t number) {
    const std::lock_guard<std::mutex> guard(lock_);
    next_ = screen;
    next_number_ = number;
    if (busy_since_ == NEVER) busy_since_ = hardware_.now();
}

int64_t ScreenPainter::busy_since() const {
    const std::lock_guard<std::mutex> guard(lock_);
    return busy_since_;
}

bool ScreenPainter::take_appeared(Appeared& appeared) {
    const std::lock_guard<std::mutex> guard(lock_);
    if (appeared_.empty()) return false;
    appeared = appeared_.front();
    appeared_.pop_front();
    return true;
}

bool ScreenPainter::run() {
    if (!has_begun_) {
        begin();
        return true;
    }
    // Every screen becomes whole before the next one begins, however quickly they come.
    if (band_ == 0) {
        if (!take_next()) return false;
        layout_ = lay_out(screen_);
    }
    paint_band();
    band_ = (band_ + 1) % BANDS;
    if (band_ != 0) return true;
    if (watcher_) watcher_(screen_);
    const std::lock_guard<std::mutex> guard(lock_);
    appeared_.push_back({number_, hardware_.now()});
    busy_since_ = next_ ? hardware_.now() : NEVER;
    return next_.has_value();
}

void ScreenPainter::begin() {
    has_begun_ = true;
    hardware_.make_output(pins::SCREEN_RESET, false);
    hardware_.wait_until(hardware_.now() + RESET_US);
    hardware_.write(pins::SCREEN_RESET, true);
    hardware_.wait_until(hardware_.now() + AFTER_RESET_US);
    bus_.begin(pins::SCREEN_SCL, NO_PIN, pins::SCREEN_SDA, NO_PIN);
    display_.init(SCREEN_WIDTH, SCREEN_HEIGHT, SPI_MODE3);
    display_.setRotation(SCREEN_ROTATION);
    display_.setSPISpeed(BUS_HERTZ);  // `init` has set its own
    display_.fillScreen(0);           // as in `shown_`
}

bool ScreenPainter::take_next() {
    const std::lock_guard<std::mutex> guard(lock_);
    if (!next_) return false;
    screen_ = std::move(*next_);
    number_ = next_number_;
    next_.reset();
    return true;
}

// Sends the smallest rectangle that holds everything that is another dot than before.
void ScreenPainter::paint_band() {
    const int top = band_ * Band::ROWS;
    rows_.begin_at(top);
    draw(layout_, rows_, top, top + Band::ROWS - 1);

    int x0 = SCREEN_WIDTH, x1 = -1, y0 = Band::ROWS, y1 = -1;
    for (int y = 0; y < Band::ROWS; y++) {
        const uint16_t *const now = rows_.row(y), *const before = &shown_[(top + y) * SCREEN_WIDTH];
        for (int x = 0; x < SCREEN_WIDTH; x++) {
            if (now[x] == before[x]) continue;
            x0 = std::min(x0, x);
            x1 = std::max(x1, x);
            y0 = std::min(y0, y);
            y1 = y;
        }
    }
    if (y1 < 0) return;
    std::copy_n(rows_.row(0), Band::ROWS * SCREEN_WIDTH, &shown_[top * SCREEN_WIDTH]);
    const int width = x1 - x0 + 1, height = y1 - y0 + 1;
    for (int y = 0; y < height; y++) std::copy_n(rows_.row(y0 + y) + x0, width, rows_.row(0) + y * width);
    display_.startWrite();
    display_.setAddrWindow(x0, top + y0, width, height);
    display_.writePixels(rows_.row(0), width * height);
    display_.endWrite();
}
