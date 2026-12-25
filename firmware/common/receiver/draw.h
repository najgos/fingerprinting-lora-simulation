// Paints a screen on a display, or on a `GFXcanvas16` in the memory. On the computer both are the same library.
#pragma once

#include <Adafruit_GFX.h>

#include "layout.h"

// The whole display, whatever was on it before. Uses no memory of its own.
void draw(const Layout& layout, Adafruit_GFX& display);
