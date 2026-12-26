// The display of the receiver at its pins, an ST7789, as the library of Adafruit draws on it.
#pragma once

#include <Adafruit_ST7789.h>

#include "hardware.h"

class Panel : public Adafruit_ST7789 {
public:
    Panel(Hardware& hardware, SPIClass& bus);

    // Before the first drawing: resets the display, which is all black then and turned by SCREEN_ROTATION. Takes a
    // quarter of a second.
    void start();

private:
    Hardware& hardware_;
    SPIClass& bus_;
};
