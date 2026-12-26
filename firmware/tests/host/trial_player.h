// Plays the trial programs from power-up on: the commands `radio-trial` and so on, see "Interface", stage 5, in
// firmware/docs/decisions.md. It holds no rule of a trial: those are in bringup/, and behind the pins is `PlayedBoard`.
#pragma once

#include <istream>
#include <string>
#include <vector>

bool is_trial(const std::string& name);
int play_trial(const std::string& name, const std::vector<std::string>& options, std::istream& events);
