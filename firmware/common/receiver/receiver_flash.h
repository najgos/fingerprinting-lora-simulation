// The flash of the receiver. Its operations stop the whole chip, one after the other. When they have held up the
// display for a while it may finish its screen in between: so the person sees `SAVING` when that takes long.
#pragma once

#include "flash.h"
#include "screen_painter.h"

class ReceiverFlash : public Flash {
public:
    ReceiverFlash(Flash& flash, const ScreenPainter& painter, Hardware& hardware)
        : flash_(flash), painter_(painter), hardware_(hardware) {}

    int64_t busy() const { return busy_; }  // for how long it has stopped the chip so far, in us

    uint32_t size() const override { return flash_.size(); }
    bool read(uint32_t address, void* data, uint32_t size) override { return flash_.read(address, data, size); }
    bool program(uint32_t address, const void* data, uint32_t size) override;
    bool erase(uint32_t address) override;

private:
    template <typename Operation>
    bool operate(const Operation& operation);

    Flash& flash_;
    const ScreenPainter& painter_;
    Hardware& hardware_;
    int64_t busy_ = 0;
    int64_t held_up_since_ = NEVER;  // the display
};
