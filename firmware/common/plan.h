// The plan of a site, `plan.csv`: read and checked once from beginning to end. The nodes stay in the file, there can be
// 40,000 of them; a node is fetched when it is needed.
#pragma once

#include <string>
#include <vector>

#include "file_system.h"
#include "frame.h"
#include "radio_settings.h"

struct Point {
    int32_t x, y;  // mm
};

struct Plan {
    uint32_t site;
    std::string name;
    Point area;  // width and height
    Point stations[STATIONS];
    RadioSettings radio;
    uint32_t period_ms;
    uint32_t frames;  // cycles in one measurement
    uint32_t nodes;   // how many, numbered from 1

    std::vector<uint32_t> places;  // where in the file every 64th node stands, beginning with node 1
};

// Reads a file just opened. The result is why the plan is refused, in words for the user, or empty when it is good.
// Only then `plan` can be used.
std::string read_plan(OpenFile& file, Plan& plan);

// Fetches a node, 1 to `plan.nodes`, from the file of the plan: at most 64 lines are gone through. Fails when the file
// cannot be read or is another one now.
Status read_node(OpenFile& file, const Plan& plan, uint32_t number, Point& node);
