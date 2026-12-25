#include "walk_files.h"

#include <algorithm>
#include <cmath>

namespace {

// "Header" of `walk.csv` in the document. `lrintf` rounds a half to the even number.
uint32_t frames_without_map(uint32_t period_ms) {
    return std::max(1L, std::lrintf(2000.0f / period_ms));
}

}  // namespace

void WalkFiles::take_from(const Plan& plan) {
    site = plan.site;
    payload = plan.radio.payload;
    period_ms = plan.period_ms;
    frames = frames_without_map(plan.period_ms);
}

void WalkFiles::take_from(const Map& chosen) {
    map = chosen;
    site = chosen.header.site;
    payload = chosen.header.payload;
    period_ms = chosen.header.period_ms;
    frames = chosen.header.frames;
}

std::string read_walk_files(Store& store, const WalkNames& names, void* memory, uint32_t memory_bytes,
                            WalkFiles& files) {
    files = WalkFiles{};
    std::unique_ptr<OpenFile> file;
    std::string problem;
    std::optional<uint32_t> site;  // of the plan
    if (!names.plan.empty()) {
        Plan plan;
        problem = open_to_read(store, names.plan, file);
        if (problem.empty()) problem = read_plan(*file, plan);
        if (!problem.empty()) return problem;
        site = plan.site;
        files.take_from(plan);
    }
    if (!names.map.empty()) {
        Map map;
        problem = open_to_read(store, names.map, file);
        if (problem.empty()) problem = read_map(*file, site, memory, memory_bytes, map);
        if (!problem.empty()) return problem;
        files.take_from(map);
    }
    if (!names.route.empty()) {
        problem = open_to_read(store, names.route, file);
        if (problem.empty()) problem = files.route.emplace().read(*file, files.site);
    }
    return problem;
}
