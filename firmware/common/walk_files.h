// What the person has chosen for walks: the map, or without one the plan, and the route.
#pragma once

#include <optional>

#include "map.h"
#include "plan.h"
#include "route.h"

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
