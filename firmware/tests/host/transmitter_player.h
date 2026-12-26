// Plays a whole station from power-up on: the command `transmitter`, see "Interface", stage 4, in
// firmware/docs/decisions.md. It holds no rule of the station: that is `StationDevice`, and behind the pins is
// `PlayedBoard`.
#pragma once

#include <istream>
#include <string>
#include <vector>

#include "simulated_flash.h"

int play_transmitter(SimulatedFlash& flash, const std::vector<std::string>& options, std::istream& events);
