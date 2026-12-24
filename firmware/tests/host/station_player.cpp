#include "station_player.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <deque>
#include <fstream>
#include <iostream>
#include <optional>
#include <random>
#include <sstream>

#include "site_commands.h"
#include "station.h"
#include "text.h"

namespace {

constexpr int64_t NEVER = INT64_MAX;

struct Options {
    uint32_t seed = 0;
    double ppm[STATIONS] = {};
    uint32_t battery = 3700;
    bool capture = false;
};

struct Event {
    int64_t time;
    std::string word;
    uint32_t station = 0;          // `on`, `off` and `late`
    uint32_t delay = 0;            // `late`
    bool together[STATIONS] = {};  // `apart`: the stations of one group
    std::vector<uint8_t> bytes;    // `foreign` and `damaged`
};

bool read_options(const std::vector<std::string>& texts, Options& options) {
    for (size_t i = 0; i < texts.size(); i++) {
        if (texts[i] == "--capture") {
            options.capture = true;
            continue;
        }
        if (i + 1 == texts.size()) return false;
        const std::string& name = texts[i];
        const std::string& value = texts[++i];
        if (name == "--seed") {
            if (!read_number(value, options.seed)) return false;
        } else if (name == "--battery") {
            if (!read_number(value, options.battery) || options.battery > UINT16_MAX) return false;
        } else if (name == "--ppm") {
            std::string_view parts[STATIONS];
            if (!split(value, parts)) return false;
            for (int s = 0; s < STATIONS; s++) {
                const std::string part(parts[s]);
                char* end;
                options.ppm[s] = std::strtod(part.c_str(), &end);
                if (part.empty() || *end != 0 || !(std::abs(options.ppm[s]) <= 1000)) return false;
            }
        } else {
            return false;
        }
    }
    return true;
}

bool read_event(const std::string& line, Event& event) {
    std::istringstream text(line);
    std::string value, more;
    if (!(text >> event.time >> event.word) || event.time < 0) return false;
    if (event.word == "end" || event.word == "together") return !(text >> more);
    if (!(text >> value) || (event.word == "late" && !(text >> event.delay)) || text >> more) return false;
    if (event.word == "on" || event.word == "off" || event.word == "late") {
        return read_number(value, event.station) && event.station >= 1 && event.station <= STATIONS;
    }
    if (event.word == "apart") {
        std::istringstream numbers(value);
        std::string part;
        while (std::getline(numbers, part, ',')) {
            uint32_t number;
            if (!read_number(part, number) || number < 1 || number > STATIONS) return false;
            event.together[number - 1] = true;
        }
        return true;
    }
    if ((event.word != "foreign" && event.word != "damaged") || value.size() % 2 != 0) return false;
    for (size_t i = 0; i < value.size(); i += 2) {
        uint32_t byte;
        if (!read_number(value.substr(i, 2), byte, 16)) return false;
        event.bytes.push_back(byte);
    }
    return true;
}

// A file on the computer.
class LocalFile : public OpenFile {
public:
    explicit LocalFile(const std::string& path) : file_(path, std::ios::binary) {}
    bool is_open() const { return file_.is_open(); }
    int32_t read(void* data, uint32_t size) override {
        file_.read(static_cast<char*>(data), size);
        return file_.bad() ? -1 : static_cast<int32_t>(file_.gcount());
    }
    Status seek(uint32_t position) override {
        file_.clear();
        return file_.seekg(position) ? Status::ok : Status::failed;
    }
    Status write(const void*, uint32_t) override { return Status::failed; }
    Status sync() override { return Status::failed; }

private:
    std::ifstream file_;
};

// The clock of a station: it begins at 0 when the station is switched on.
struct Clock {
    int64_t switched_on;
    double speed;

    int64_t shown_at(int64_t time) const { return std::floor((time - switched_on) * speed); }
    int64_t time_of(int64_t shown) const {  // the first moment at which it shows this
        int64_t time = switched_on + static_cast<int64_t>(shown / speed);
        while (shown_at(time) >= shown) time--;
        while (shown_at(time) < shown) time++;
        return time;
    }
};

struct OnAir {
    int station;  // from 0
    int64_t start, end;
    std::vector<uint8_t> bytes;
    bool whole = true;  // false when the station was switched off meanwhile
};

struct Device {
    Clock clock;
    std::optional<Station> station;  // none while it is switched off
    int64_t listens_since = 0;
    bool sends = false;  // from the moment it stops listening
    int64_t wake = NEVER;
    int64_t held_up_until = 0;
};

class Radio {
public:
    Radio(const Plan& plan, const Options& options)
        : plan_(plan), options_(options), air_(time_on_air_us(plan.radio)), random_(options.seed) {
        for (auto& row : strength_) {
            for (double& strength : row) strength = random_();
        }
    }

    void play(const std::vector<Event>& events) {
        for (const Event& event : events) {
            run_until(event.time);
            if (event.word == "end") return;
            happens(event);
        }
    }

private:
    // Everything before `time`, and the frames that end just then.
    void run_until(int64_t time) {
        for (;;) {
            const auto frame = std::min_element(on_air_.begin(), on_air_.end(), [](const OnAir& a, const OnAir& b) {
                return a.end < b.end;
            });
            const auto device = std::min_element(devices_, devices_ + STATIONS, [](const Device& a, const Device& b) {
                return a.wake < b.wake;
            });
            const int64_t end = frame == on_air_.end() ? NEVER : frame->end;
            now_ = std::min({end, device->wake, time});
            if (end > time && device->wake >= time) return;
            if (end <= device->wake) {
                const OnAir ended = *frame;
                on_air_.erase(frame);
                gone_.push_back(ended);
                arrives(ended);
            } else {
                wakes(device - devices_);
            }
        }
    }

    void happens(const Event& event) {
        Device& device = devices_[event.station == 0 ? 0 : event.station - 1];
        if (event.word == "on" && !device.station) {
            device.clock = {event.time, 1 + options_.ppm[event.station - 1] / 1e6};
            device.station.emplace(StationFiles{static_cast<uint8_t>(event.station), plan_}, 0, random_());
            device.listens_since = event.time;
            device.held_up_until = 0;
            device.sends = false;
            set_wake(device);
        } else if (event.word == "off") {
            device.station.reset();
            device.wake = NEVER;
            for (OnAir& frame : on_air_) {
                if (frame.station != static_cast<int>(event.station) - 1) continue;
                frame.whole = false;
                frame.end = event.time;
                frame.start = std::min(frame.start, event.time);
            }
        } else if (event.word == "late" && device.station && !device.sends) {
            device.held_up_until = device.wake + event.delay;
            set_wake(device);
        } else if (event.word == "apart" || event.word == "together") {
            std::copy(event.together, event.together + STATIONS, group_);
        } else if (event.word == "foreign" || event.word == "damaged") {
            for (int s = 0; s < STATIONS; s++) {
                const bool sends = std::any_of(on_air_.begin(), on_air_.end(), [&](const OnAir& frame) {
                    return frame.station == s && frame.start <= event.time;
                });
                if (devices_[s].station && !sends) receive(s, event.time, event.bytes, event.word == "foreign");
            }
        }
    }

    void wakes(int s) {
        Device& device = devices_[s];
        Transmission transmission;
        if (device.station->run(device.clock.shown_at(now_), random_(), options_.battery, transmission)) {
            const int64_t start = device.clock.time_of(transmission.start);
            on_air_.push_back({s, start, start + air_, transmission.bytes});
            device.sends = true;
        }
        set_wake(device);
    }

    void arrives(const OnAir& frame) {
        while (gone_.front().end < frame.end - 2 * air_) gone_.pop_front();
        if (!frame.whole) return;
        std::printf("%lld %d ", static_cast<long long>(frame.end), frame.station + 1);
        for (const uint8_t byte : frame.bytes) std::printf("%02X", byte);
        std::printf("\n");

        Device& sender = devices_[frame.station];
        sender.sends = false;
        sender.listens_since = frame.end + Station::SWITCH_US;
        set_wake(sender);
        for (int s = 0; s < STATIONS; s++) {
            if (hears(s, frame)) receive(s, frame.end, frame.bytes, true);
        }
    }

    // It listens during the whole frame, and no other one that it can hear overlaps this one.
    bool hears(int s, const OnAir& frame) const {
        const Device& device = devices_[s];
        if (!device.station || device.sends || device.listens_since > frame.start) return false;
        if (group_[s] != group_[frame.station]) return false;
        const auto disturbs = [&](const OnAir& other) {
            return other.station != frame.station && other.start < frame.end && other.end > frame.start &&
                   group_[s] == group_[other.station] &&
                   !(options_.capture && strength_[s][other.station] < strength_[s][frame.station]);
        };
        return std::none_of(on_air_.begin(), on_air_.end(), disturbs) &&
               std::none_of(gone_.begin(), gone_.end(), disturbs);
    }

    void receive(int s, int64_t time, const std::vector<uint8_t>& bytes, bool intact) {
        Device& device = devices_[s];
        device.station->received(device.clock.shown_at(time), bytes.data(), bytes.size(), intact);
        if (!device.sends) set_wake(device);
    }

    void set_wake(Device& device) {
        const int64_t wake = device.clock.time_of(device.station->wake_at());
        device.wake = device.sends ? NEVER : std::max({now_, wake, device.held_up_until});
    }

    const Plan& plan_;
    const Options& options_;
    const int64_t air_;
    int64_t now_ = 0;
    std::mt19937 random_;
    double strength_[STATIONS][STATIONS];  // [receiver][sender]
    Device devices_[STATIONS];
    bool group_[STATIONS] = {};  // only stations of the same group hear each other
    std::vector<OnAir> on_air_;
    std::deque<OnAir> gone_;  // frames that ended a short while ago
};

}  // namespace

int play_stations(const std::string& path, const std::vector<std::string>& texts) {
    Options options;
    if (!read_options(texts, options)) return refuse("wrong option of stations");
    LocalFile file(path);
    if (!file.is_open()) return refuse("the file of the plan cannot be read");
    Plan plan;
    const std::string problem = read_plan(file, plan);
    if (!problem.empty()) return refuse(problem);

    std::vector<Event> events;
    std::string line;
    while (std::getline(std::cin, line)) {
        Event event;
        if (!read_event(line, event) || (!events.empty() && event.time < events.back().time)) {
            return refuse("wrong event " + line);
        }
        events.push_back(event);
    }
    Radio(plan, options).play(events);
    return 0;
}
