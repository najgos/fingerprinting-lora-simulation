// What is known of the four stations from their frames, for the screen: signal and battery.
#pragma once

#include "recording.h"
#include "screen.h"

constexpr uint16_t WEAK_BATTERY = 3500;  // mV; below it a battery is weak, of the receiver too

// Never reads a clock. Every time is in microseconds of the receiver's own clock.
class HeardStations {
public:
    void listen(uint32_t period_ms);  // from now on; the signals before do not count any more

    void received(const Frame& frame, Signal signal, int64_t end);  // of the site, and intact

    int64_t wake_at() const;  // when a station becomes silent
    void run(int64_t now);

    std::optional<uint16_t> battery(uint8_t station) const { return stations_[station - 1].battery; }  // mV

    void show(Screen& screen) const;  // the four with their signals

private:
    struct Station {
        bool is_silent = true;  // no frame in the last three periods
        int64_t last = 0;       // when its last frame ended
        uint8_t rssi = 0;       // as the chip reports it
        std::optional<uint16_t> battery;  // of its last frame since power-up
    };
    int64_t silent_at(const Station& station) const { return station.last + 3 * period_ + 1; }

    int64_t period_ = 0;
    Station stations_[STATIONS];
};
