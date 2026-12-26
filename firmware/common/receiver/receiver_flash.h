// The flash of the receiver. Writing stops the whole chip, and reading keeps the task of the files at work, which comes
// before that of the display. When one operation after the other has held up the display for a while, it may finish its
// screen in between: so the person sees `READING` or `SAVING` when that takes long.
#pragma once

#include "flash.h"
#include "screen_painter.h"

class ReceiverFlash : public Flash {
public:
    ReceiverFlash(Flash& flash, const ScreenPainter& painter, Hardware& hardware)
        : flash_(flash), painter_(painter), hardware_(hardware) {}

    int64_t busy() const { return busy_; }  // for how long it has stopped the chip so far, in us

    uint32_t size() const override { return flash_.size(); }
    bool read(uint32_t address, void* data, uint32_t size) override;
    bool program(uint32_t address, const void* data, uint32_t size) override;
    bool erase(uint32_t address) override;

private:
    void let_display_finish();
    template <typename Operation>
    bool stop_chip(const Operation& operation);

    Flash& flash_;
    const ScreenPainter& painter_;
    Hardware& hardware_;
    int64_t busy_ = 0;
    int64_t held_up_since_ = NEVER;  // the display
};
