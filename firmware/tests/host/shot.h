// A picture of a screen, as the display of the receiver would show it.
#pragma once

#include <string>

#include "receiver/screen.h"

// Writes `PATH.ppm`, and what is where in it to `PATH.txt`: see "The description of a picture" under "Interface" in
// firmware/docs/decisions.md. False when a file cannot be written.
bool take_shot(const Screen& screen, const std::string& path);
