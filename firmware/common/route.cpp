#include "route.h"

#include "text.h"

namespace {

constexpr uint32_t MOST_POINTS = 999;
constexpr uint32_t HEADER_LINES = 3;

const char* const CUT_OFF = "the route is cut off, copy it again";

}  // namespace

std::string Route::read(OpenFile& file, uint32_t site) {
    places_.clear();
    ends_.clear();
    LineReader reader(file);
    if (reader.next()) {
        if (is_edited(reader.line())) return "an editor has changed the route, take the one the program has written";
        if (reader.line() != "#lorasim-route,1") return "this is no route, or one for another version of the firmware";
    }
    for (uint32_t count = 2; reader.next(); count++) {
        if (!reader.is_whole()) return CUT_OFF;
        const std::string_view line = reader.line();
        bool good;
        if (count == 2) {
            uint32_t found;
            good = read_site(line, found);
            if (good && found != site) return "the route is of another site";
        } else if (count == HEADER_LINES) {
            good = line == "point,x_m,y_m";
        } else {
            if (points() == MOST_POINTS) return "the route has more than 999 checkpoints";
            Point point;
            good = read_point(line, points() + 1, point);
            places_ += line.substr(line.find(',') + 1);
            ends_.push_back(places_.size());
        }
        if (!good) return "line " + std::to_string(count) + " of the route is wrong";
    }
    if (reader.status() != Status::ok) return "the flash could not be read";
    return points() < 2 ? CUT_OFF : "";
}

std::string_view Route::place(uint32_t point) const {
    const uint32_t start = point == 1 ? 0 : ends_[point - 2];
    return std::string_view(places_).substr(start, ends_[point - 1] - start);
}
