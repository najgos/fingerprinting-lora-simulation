// Plays four stations with a fake radio.
#pragma once

#include <string>
#include <vector>

// The command `stations`, see "Interface" in firmware/docs/decisions.md. `plan` is a file on the computer. Reads the
// events from stdin; the result is the exit code. For the tests there is more:
//  - The option `--capture`: the strongest of several overlapping frames is received, as real radios often do. How
//    strong each station hears each other one is chosen at random.
//  - The event `late N US`: station N was held up, its next call comes US microseconds late.
int play_stations(const std::string& plan, const std::vector<std::string>& options);
