// What makes a device a station of a site: its number in `station.txt` and the plan in `plan.csv`.
#pragma once

#include "plan.h"
#include "store.h"

struct StationFiles {
    uint8_t number;  // 1 to 4
    Plan plan;
};

// The result is what is missing or wrong, in words for the user, or empty when `files` can be used.
std::string read_station_files(Store& store, StationFiles& files);
