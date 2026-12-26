// Paints a screen on a display, or on a `GFXcanvas16` in the memory. On the computer both are the same library.
#pragma once

#include <Adafruit_GFX.h>

#include "layout.h"

// The whole display, whatever was on it before. Uses no memory of its own. Whoever keeps only the rows from `first` to
// `last` says so: what lies outside of them may be left out.
void draw(const Layout& layout, Adafruit_GFX& display, int first = 0, int last = SCREEN_HEIGHT - 1);
