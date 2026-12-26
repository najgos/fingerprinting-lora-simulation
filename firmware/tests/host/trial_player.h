// Plays the trial programs from power-up on: the command `radio-trial`, see "Interface", stage 5, in
// .autopilot/DECISIONS.md. It holds no rule of a trial: those are in bringup/, and behind the pins is `PlayedBoard`.
#pragma once

#include <istream>
#include <string>
#include <vector>

int play_radio_trial(const std::vector<std::string>& options, std::istream& events);
