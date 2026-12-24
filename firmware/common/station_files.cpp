#include "station_files.h"

#include <string_view>

namespace {

const char* const WRONG_NUMBER = "station.txt must hold the number of the station, 1 to 4, and nothing else";
const char* const UNREADABLE = "the flash could not be read";

std::string open(Store& store, const std::string& name, std::unique_ptr<OpenFile>& file) {
    const Status status = store.open(name, file);
    if (status == Status::not_found) return "there is no file " + name;
    return status == Status::ok ? "" : UNREADABLE;
}

// Spaces and line ends around the number do not matter.
std::string read_number_file(OpenFile& file, uint8_t& number) {
    number = 0;
    char part[64];
    int32_t size;
    while ((size = file.read(part, sizeof part)) > 0) {
        for (const char c : std::string_view(part, size)) {
            if (c == ' ' || c == '\t' || c == '\r' || c == '\n') continue;
            if (number != 0 || c < '1' || c > '0' + STATIONS) return WRONG_NUMBER;
            number = c - '0';
        }
    }
    if (size < 0) return UNREADABLE;
    return number == 0 ? WRONG_NUMBER : "";
}

}  // namespace

std::string read_station_files(Store& store, StationFiles& files) {
    std::unique_ptr<OpenFile> file;
    std::string problem = open(store, "station.txt", file);
    if (problem.empty()) problem = read_number_file(*file, files.number);
    if (problem.empty()) problem = open(store, "plan.csv", file);
    return problem.empty() ? read_plan(*file, files.plan) : problem;
}
