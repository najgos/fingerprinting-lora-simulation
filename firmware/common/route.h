// The checkpoints of a walk, `route.csv`.
#pragma once

#include <string>
#include <string_view>
#include <vector>

#include "file_system.h"

// About 25 kB with 999 checkpoints.
class Route {
public:
    // Reads a file just opened. `site`: the one of the map in use, or without a map the one of the plan. The result is
    // why the route is refused, in words for the user, or empty when it is good. Only then the route can be used.
    std::string read(OpenFile& file, uint32_t site);

    uint32_t points() const { return ends_.size(); }  // the checkpoints, numbered from 1
    std::string_view place(uint32_t point) const;     // `20.0,10.0`, exactly as it stands in the file

private:
    std::string places_;          // one behind the other
    std::vector<uint32_t> ends_;  // of each of them
};
