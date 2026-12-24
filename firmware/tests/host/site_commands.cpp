#include "site_commands.h"

#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <optional>

#include "cycle_clock.h"
#include "station_files.h"
#include "text.h"

namespace {

std::string metres(int32_t millimetres) {
    char text[16];
    std::snprintf(text, sizeof text, "%s%d.%03d", millimetres < 0 ? "-" : "", std::abs(millimetres) / 1000,
                  std::abs(millimetres) % 1000);
    std::string shown = text;
    while (shown.back() == '0' && shown[shown.size() - 2] != '.') shown.pop_back();
    return shown;
}

const char* optimisation(const RadioSettings& radio) {
    return low_data_rate_optimisation(radio) ? "on" : "off";
}

void print(const Plan& plan) {
    const RadioSettings& radio = plan.radio;
    std::cout << "site " << hex(plan.site) << "\nname " << plan.name << "\nnodes " << plan.nodes << "\nframes "
              << plan.frames << "\nperiod " << plan.period_ms << "\nradio " << radio.frequency << " "
              << +radio.spreading_factor << " " << radio.bandwidth << " " << +radio.power << " " << +radio.payload
              << " " << optimisation(radio) << "\n";
}

}  // namespace

bool read_bytes(const std::string& text, std::vector<uint8_t>& bytes) {
    for (size_t i = 0; i < text.size(); i += 2) {
        uint32_t byte;
        if (text.size() % 2 != 0 || !read_number(text.substr(i, 2), byte, 16)) return false;
        bytes.push_back(byte);
    }
    return true;
}

int show_plan(OpenFile& file, const std::vector<std::string>& nodes) {
    Plan plan;
    const std::string problem = read_plan(file, plan);
    if (!problem.empty()) return refuse(problem);
    std::string shown;
    for (const std::string& text : nodes) {
        uint32_t number;
        Point node;
        if (!read_number(text, number) || read_node(file, plan, number, node) != Status::ok) {
            return refuse("the plan has no node " + text);
        }
        shown += "node " + text + " " + metres(node.x) + " " + metres(node.y) + "\n";
    }
    print(plan);
    std::cout << shown;
    return 0;
}

int show_station(Store& store) {
    StationFiles files;
    const std::string problem = read_station_files(store, files);
    if (!problem.empty()) return refuse(problem);
    std::cout << "station " << +files.number << "\n";
    print(files.plan);
    return 0;
}

int radio() {
    std::optional<CycleClock> clock;
    std::string word;
    while (std::cin >> word) {
        if (word == "make") {
            std::string site;
            uint32_t station, counter, battery, payload, number = 0;
            std::cin >> site >> station >> counter >> battery >> payload;
            read_number(site, number, 16);
            std::vector<uint8_t> bytes(payload, 0xEE);
            make_frame({number, static_cast<uint8_t>(station), counter, static_cast<uint16_t>(battery)}, bytes.data(),
                       payload);
            for (const uint8_t byte : bytes) std::printf("%02X", byte);
            std::printf("\n");
        } else if (word == "read") {
            std::string site, text;
            std::cin >> site >> text;
            uint32_t number = 0;
            read_number(site, number, 16);
            std::vector<uint8_t> bytes;
            read_bytes(text, bytes);
            Frame frame;
            if (read_frame(bytes.data(), bytes.size(), number, frame)) {
                std::cout << +frame.station << " " << frame.counter << " " << frame.battery << "\n";
            } else {
                std::cout << "none\n";
            }
        } else if (word == "air") {
            uint32_t spreading_factor, bandwidth, payload;
            std::cin >> spreading_factor >> bandwidth >> payload;
            const RadioSettings radio = {868100000, bandwidth, static_cast<uint8_t>(spreading_factor), 13,
                                         static_cast<uint8_t>(payload)};
            std::cout << time_on_air_us(radio) << " " << optimisation(radio) << "\n";
        } else if (word == "turn") {
            uint32_t station, period;
            std::cin >> station >> period;
            std::cout << frame_end_us(station, period) << "\n";
        } else if (word == "clock") {
            uint32_t period;
            int64_t now;
            std::cin >> period >> now;
            clock.emplace(period, now);
        } else if (word == "heard" && clock) {
            int64_t end;
            uint32_t station, counter;
            std::cin >> end >> station >> counter;
            const CycleClock::Heard heard = clock->received(end, {0, static_cast<uint8_t>(station), counter, 0});
            std::cout << clock->cycle() << " " << clock->begin_of(clock->cycle()) << " " << heard.cycle
                      << (heard.jumped ? " jumped\n" : " follows\n");
        } else if (word == "cycle" && clock) {
            int64_t now;
            std::cin >> now;
            clock->go_on_to(now);
            std::cout << clock->cycle() << " " << clock->begin_of(clock->cycle()) << " " << clock->next(now) << "\n";
        } else {
            return refuse("wrong question " + word);
        }
    }
    return 0;
}
