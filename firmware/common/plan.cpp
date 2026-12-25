#include "plan.h"

#include <algorithm>
#include <cstdlib>

#include "text.h"

namespace {

constexpr uint32_t MOST_NODES = 40000;
constexpr uint32_t NODES_PER_PLACE = 64;
constexpr uint32_t LARGEST_METRES = 2000000;  // so that millimetres fit into 32 bits
constexpr int LEAST_POWER = -9, MOST_POWER = 22;  // dBm, the range of the SX1262
constexpr uint32_t HEADER_LINES = 12;

const char* const CUT_OFF = "the plan is cut off, copy it again";

// `-61.5` or `12`: at least one digit on both sides of the point, no plus sign, no exponent.
struct Decimal {
    bool negative = false;
    uint32_t whole = 0;         // UINT32_MAX for a larger one
    std::string_view fraction;  // its digits
};

bool read_decimal(std::string_view text, Decimal& decimal) {
    decimal.negative = !text.empty() && text[0] == '-';
    if (decimal.negative) text.remove_prefix(1);
    const size_t point = text.find('.');
    const std::string_view whole = text.substr(0, point);
    decimal.fraction = {};
    if (point != std::string_view::npos) {
        decimal.fraction = text.substr(point + 1);
        if (decimal.fraction.empty()) return false;
    }
    const char* const digits = "0123456789";
    if (whole.empty() || whole.find_first_not_of(digits) != std::string_view::npos ||
        decimal.fraction.find_first_not_of(digits) != std::string_view::npos) {
        return false;
    }
    if (!read_number(whole, decimal.whole)) decimal.whole = UINT32_MAX;
    return true;
}

// More than LARGEST_METRES become one more, see `is_too_far`.
bool read_metres(std::string_view text, int32_t& millimetres) {
    Decimal decimal;
    if (!read_decimal(text, decimal) || decimal.fraction.size() > 3) return false;
    millimetres = std::min(decimal.whole, LARGEST_METRES + 1);
    for (size_t i = 0; i < 3; i++) {
        millimetres = millimetres * 10 + (i < decimal.fraction.size() ? decimal.fraction[i] - '0' : 0);
    }
    if (decimal.negative) millimetres = -millimetres;
    return true;
}

bool is_too_far(const Point& point) {
    return std::max(std::abs(point.x), std::abs(point.y)) / 1000 > static_cast<int32_t>(LARGEST_METRES);
}

// Rounded down: -0.5 is -1. More than 99 become 99.
bool read_power(std::string_view text, int8_t& power) {
    Decimal decimal;
    if (!read_decimal(text, decimal)) return false;
    const int whole = std::min<uint32_t>(decimal.whole, 99);
    const bool between = decimal.fraction.find_first_not_of('0') != std::string_view::npos;
    power = decimal.negative ? -whole - between : whole;
    return true;
}

bool in_range(std::string_view text, uint32_t least, uint32_t most, uint32_t& number) {
    return read_number(text, number) && number >= least && number <= most;
}

// One function for each kind of line: whether it is as the program writes it.

bool read_site(std::string_view line, uint32_t& site) {
    std::string_view parts[2];
    // `hex` finds capitals and a wrong number of digits.
    return split(line, parts) && parts[0] == "#site" && read_number(parts[1], site, 16) && hex(site) == parts[1];
}

bool read_name(std::string_view line, std::string& name) {
    std::string_view parts[2];
    if (!split(line, parts) || parts[0] != "#name" || parts[1].empty() || parts[1].size() > 40) return false;
    name = parts[1];
    return std::all_of(name.begin(), name.end(), [](char c) {
        return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == ' ' || c == '-' ||
               c == '_';
    });
}

bool read_area(std::string_view line, Point& area) {
    std::string_view parts[3];
    return split(line, parts) && parts[0] == "#area" && read_metres(parts[1], area.x) &&
           read_metres(parts[2], area.y) && area.x > 0 && area.y > 0;
}

// Also for the nodes, which have no word at the beginning.
bool read_numbered(std::string_view line, uint32_t number, Point& point) {
    std::string_view parts[3];
    uint32_t found;
    return split(line, parts) && read_number(parts[0], found) && found == number && read_metres(parts[1], point.x) &&
           read_metres(parts[2], point.y);
}

bool read_station(std::string_view line, uint32_t number, Point& station) {
    constexpr std::string_view WORD = "#station,";
    return line.substr(0, WORD.size()) == WORD && read_numbered(line.substr(WORD.size()), number, station);
}

bool read_radio(std::string_view line, RadioSettings& radio) {
    std::string_view parts[6];
    uint32_t frequency, spreading_factor, bandwidth, payload;
    int8_t power;
    if (!split(line, parts) || parts[0] != "#radio" || !in_range(parts[1], 863000000, 870000000, frequency) ||
        !in_range(parts[2], 7, 12, spreading_factor) || !read_number(parts[3], bandwidth) ||
        !read_power(parts[4], power) || !in_range(parts[5], FRAME_BYTES, 255, payload)) {
        return false;
    }
    if (bandwidth != 125000 && bandwidth != 250000 && bandwidth != 500000) return false;
    radio = {frequency, bandwidth, static_cast<uint8_t>(spreading_factor), power, static_cast<uint8_t>(payload)};
    return true;
}

bool read_setting(std::string_view line, std::string_view word, uint32_t most, uint32_t& number) {
    std::string_view parts[2];
    return split(line, parts) && parts[0] == word && in_range(parts[1], 1, most, number);
}

// The lines 2 to 12.
bool read_header(std::string_view line, uint32_t count, Plan& plan) {
    switch (count) {
        case 2: return read_site(line, plan.site);
        case 3: return read_name(line, plan.name);
        case 4: return read_area(line, plan.area);
        case 5:
        case 6:
        case 7:
        case 8: return read_station(line, count - 4, plan.stations[count - 5]);
        case 9: return read_radio(line, plan.radio);
        case 10: return read_setting(line, "#period", UINT32_MAX, plan.period_ms);
        case 11: return read_setting(line, "#frames", 1000, plan.frames);
        default: return line == "node,x_m,y_m";
    }
}

// What the program can write and the devices cannot use: the reason, or an empty text.
std::string unusable(const Plan& plan) {
    if (is_too_far(plan.area) || std::any_of(plan.stations, plan.stations + STATIONS, is_too_far)) {
        return "the site is larger than 2000 km, make a new one with smaller --width, --height and --stations";
    }
    if (plan.radio.power < LEAST_POWER || plan.radio.power > MOST_POWER) {
        return "the radio can send with -9 to 22 dBm, make a new site with another --tx";
    }
    if ((uint64_t{time_on_air_us(plan.radio)} + LEAST_PAUSE_US) * STATIONS > uint64_t{plan.period_ms} * 1000) {
        return "the period of the plan is too short for the frames of four stations, take the plan the program has"
               " written";
    }
    return "";
}

bool is_edited(std::string_view first_line) {
    return first_line.substr(0, 3) == "\xEF\xBB\xBF" || (!first_line.empty() && first_line.back() == '\r');
}

}  // namespace

std::string read_plan(OpenFile& file, Plan& plan) {
    plan = Plan{};
    LineReader reader(file);
    if (reader.next()) {
        if (is_edited(reader.line())) return "an editor has changed the plan, take the one the program has written";
        if (reader.line() != "#lorasim-plan,1") return "this is no plan, or one for another version of the firmware";
    }
    for (uint32_t count = 2; reader.next(); count++) {
        if (!reader.is_whole()) return CUT_OFF;
        bool good;
        if (count <= HEADER_LINES) {
            good = read_header(reader.line(), count, plan);
        } else {
            if (plan.nodes == MOST_NODES) return "the plan has more than 40000 nodes";
            if (plan.nodes % NODES_PER_PLACE == 0) plan.places.push_back(reader.start());
            plan.nodes++;
            Point node;
            good = read_numbered(reader.line(), plan.nodes, node) && node.x >= 0 && node.x <= plan.area.x &&
                   node.y >= 0 && node.y <= plan.area.y;
        }
        if (!good) return "line " + std::to_string(count) + " of the plan is wrong";
    }
    if (reader.status() != Status::ok) return "the flash could not be read";
    return plan.nodes == 0 ? CUT_OFF : unusable(plan);
}

Status read_node(OpenFile& file, const Plan& plan, uint32_t number, Point& node) {
    if (number < 1 || number > plan.nodes) return Status::failed;
    const Status status = file.seek(plan.places[(number - 1) / NODES_PER_PLACE]);
    if (status != Status::ok) return status;
    LineReader reader(file);
    for (uint32_t skipped = 0; skipped <= (number - 1) % NODES_PER_PLACE; skipped++) {
        if (!reader.next()) return Status::failed;
    }
    return read_numbered(reader.line(), number, node) ? Status::ok : Status::failed;
}
