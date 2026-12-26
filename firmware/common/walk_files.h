// What the person has chosen for walks: the map, or without one the plan, and the route.
#pragma once

#include <optional>

#include "map.h"
#include "plan.h"
#include "route.h"
#include "store.h"

struct WalkNames {  // empty when nothing is chosen; there must be a map or a plan
    std::string map, plan, route;
};

struct WalkFiles {
    std::optional<Map> map;  // without one there is no live position
    std::optional<Route> route;

    // From the map if there is one, otherwise from the plan.
    uint32_t site;
    RadioSettings radio;
    uint32_t period_ms;
    uint32_t frames;  // cycles in one update

    void take_from(const Plan& plan);   // when there is no map
    void take_from(const Map& chosen);  // which stays as `map`
};

// `memory`: see `read_map`. It must stay as long as the files are used. The result is why a file is refused, in words
// for the user, or empty when all are good. Only then `files` can be used.
std::string read_walk_files(Store& store, const WalkNames& names, void* memory, uint32_t memory_bytes,
                            WalkFiles& files);
