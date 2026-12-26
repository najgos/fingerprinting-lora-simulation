// The command `receiver` with `--chips`: the whole receiver on a played board, from power-up on.
#pragma once

#include <istream>
#include <string>
#include <vector>

#include "simulated_flash.h"

int play_receiver_on_chips(SimulatedFlash& flash, const std::vector<std::string>& options, std::istream& events);
