#include "heard_stations.h"

#include <algorithm>

#include "cycle_clock.h"

void HeardStations::listen(uint32_t period_ms) {
    period_ = int64_t{period_ms} * 1000;
    for (Station& station : stations_) station.is_silent = true;
}

void HeardStations::received(const Frame& frame, Signal signal, int64_t end) {
    stations_[frame.station - 1] = {false, end, signal.rssi, frame.battery};
}

int64_t HeardStations::wake_at() const {
    int64_t wake = NEVER;
    for (const Station& station : stations_) {
        if (!station.is_silent) wake = std::min(wake, silent_at(station));
    }
    return wake;
}

void HeardStations::run(int64_t now) {
    for (Station& station : stations_) {
        if (now >= silent_at(station)) station.is_silent = true;
    }
}

void HeardStations::show(Screen& screen) const {
    for (uint8_t number = 1; number <= STATIONS; number++) {
        const Station& station = stations_[number - 1];
        std::string text = std::to_string(number);
        Tone tone = Tone::good;
        if (station.is_silent) {
            text += " silent";
            tone = Tone::bad;
        } else {
            text += " " + std::to_string(-((station.rssi + 1) / 2));  // half a dBm goes to the weaker side
            if (*station.battery < WEAK_BATTERY) text += " !";
        }
        if (number % 2 == 0) screen.add_beside(text, tone, Form::station);
        else screen.add(text, tone, Form::station);
    }
}
