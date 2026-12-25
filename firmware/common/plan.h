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

// From the end of a frame to the beginning of the next one: the next station must be able to hear the frame to its end
// before it gets ready to send. In the plans of the program it is 31 ms or more.
constexpr uint32_t LEAST_PAUSE_US = 2500;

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
// cannot be read, or when the node is not where it was. This does not find every change: after another plan has taken
// the place of the file, call `read_plan` again.
Status read_node(OpenFile& file, const Plan& plan, uint32_t number, Point& node);
