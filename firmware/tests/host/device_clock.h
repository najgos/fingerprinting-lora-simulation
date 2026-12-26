// The clock of a device in the time of the fake world, both in microseconds.
#pragma once

#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <string>

struct DeviceClock {
    int64_t switched_on;  // then it shows 0
    double speed;         // 1 for a clock that is right

    int64_t shown_at(int64_t time) const { return std::floor((time - switched_on) * speed); }
    int64_t time_of(int64_t shown) const {  // the first moment at which it shows this
        int64_t time = switched_on + static_cast<int64_t>(shown / speed);
        while (shown_at(time) >= shown) time--;
        while (shown_at(time) < shown) time++;
        return time;
    }
};

// How many millionths a clock is too fast, at most 1000 in both directions.
inline bool read_ppm(const std::string& text, double& ppm) {
    char* end;
    ppm = std::strtod(text.c_str(), &end);
    return !text.empty() && *end == 0 && std::abs(ppm) <= 1000;
}
