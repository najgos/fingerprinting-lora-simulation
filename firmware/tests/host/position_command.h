// The live position alone.
#pragma once

#include <string>
#include <vector>

// The command `position`, see "Interface" in firmware/docs/decisions.md. `map` is a file on the computer. Reads the
// updates from stdin; the result is the exit code.
int show_positions(const std::string& map, const std::vector<std::string>& options);
