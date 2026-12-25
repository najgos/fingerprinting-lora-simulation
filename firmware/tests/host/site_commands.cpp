#include "site_commands.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <optional>

#include "cycle_clock.h"
#include "map.h"
#include "route.h"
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

int show_map(Store& store, OpenFile& file, const std::vector<std::string>& options) {
    std::optional<uint32_t> site;
    uint32_t memory_bytes = LARGEST_MAP_MEMORY;
    for (size_t i = 0; i < options.size(); i += 2) {
        const std::string value = i + 1 < options.size() ? options[i + 1] : "";
        if (options[i] == "--plan") {
            std::unique_ptr<OpenFile> plan_file;
            if (store.open(value, plan_file) != Status::ok) return refuse("there is no file with the name of the plan");
            Plan plan;
            const std::string problem = read_plan(*plan_file, plan);
            if (!problem.empty()) return refuse(problem);
            site = plan.site;
        } else if (options[i] != "--memory" || !read_number(value, memory_bytes)) {
            return refuse("wrong option of map");
        }
    }
    memory_bytes = std::min(memory_bytes, LARGEST_MAP_MEMORY);
    std::vector<float> memory((memory_bytes + sizeof(float) - 1) / sizeof(float));
    Map map;
    const std::string problem = read_map(file, site, memory.data(), memory_bytes, map);
    if (!problem.empty()) return refuse(problem);
    const MapHeader& h = map.header;
    std::cout << "site " << hex(h.site) << "\nmap " << hex(map.id) << "\ncells " << h.nx << " " << h.ny
              << "\nparticles " << h.particles << "\nframes " << h.frames << "\nperiod " << h.period_ms << "\nradio "
              << h.frequency << " " << +h.spreading_factor << " " << h.bandwidth << " " << +h.payload << "\nrefreshed "
              << (map.is_refreshed() ? "yes" : "no") << "\nusable";
    for (uint8_t station = 1; station <= STATIONS; station++) {
        if (map.is_usable(station)) std::cout << " " << +station;
    }
    std::cout << "\n";
    return 0;
}

int show_route(OpenFile& file, const std::string& site) {
    uint32_t number;
    if (!read_number(site, number, 16)) return refuse("wrong site id");
    Route route;
    const std::string problem = route.read(file, number);
    if (!problem.empty()) return refuse(problem);
    std::cout << "points " << route.points() << "\n";
    for (uint32_t i = 1; i <= route.points(); i++) {
        std::string place(route.place(i));
        std::replace(place.begin(), place.end(), ',', ' ');
        std::cout << "point " << i << " " << place << "\n";
    }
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
