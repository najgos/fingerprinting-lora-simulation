#include "walk_files.h"

#include <algorithm>
#include <cmath>

#include "plan.h"

namespace {

// "Header" of `walk.csv` in the document. `lrintf` rounds a half to the even number.
uint32_t frames_without_map(uint32_t period_ms) {
    return std::max(1L, std::lrintf(2000.0f / period_ms));
}

}  // namespace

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
        site = files.site = plan.site;
        files.payload = plan.radio.payload;
        files.period_ms = plan.period_ms;
        files.frames = frames_without_map(plan.period_ms);
    }
    if (!names.map.empty()) {
        Map map;
        problem = open_to_read(store, names.map, file);
        if (problem.empty()) problem = read_map(*file, site, memory, memory_bytes, map);
        if (!problem.empty()) return problem;
        files.map = map;
        files.site = map.header.site;
        files.payload = map.header.payload;
        files.period_ms = map.header.period_ms;
        files.frames = map.header.frames;
    }
    if (!names.route.empty()) {
        problem = open_to_read(store, names.route, file);
        if (problem.empty()) problem = files.route.emplace().read(*file, files.site);
    }
    return problem;
}
