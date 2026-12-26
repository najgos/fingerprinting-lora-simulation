#include "screen_painter.h"

#include <algorithm>

void Band::fillRect(int16_t x, int16_t y, int16_t width, int16_t height, uint16_t color) {
    const int x0 = std::max<int>(x, 0), x1 = std::min<int>(x + width, SCREEN_WIDTH);
    const int y0 = std::max<int>(y - top_, 0), y1 = std::min<int>(y + height - top_, ROWS);
    if (x0 >= x1) return;
    for (int at = y0; at < y1; at++) std::fill(row(at) + x0, row(at) + x1, color);
}

ScreenPainter::ScreenPainter(Hardware& hardware, SPIClass& bus, Watcher watcher)
    : hardware_(hardware), panel_(hardware, bus), watcher_(std::move(watcher)),
      shown_(SCREEN_WIDTH * SCREEN_HEIGHT, 0) {}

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
        has_begun_ = true;
        panel_.start();  // it is black then, as in `shown_`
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
    panel_.startWrite();
    panel_.setAddrWindow(x0, top + y0, width, height);
    panel_.writePixels(rows_.row(0), width * height);
    panel_.endWrite();
}
