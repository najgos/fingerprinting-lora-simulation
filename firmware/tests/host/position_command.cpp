#include "position_command.h"

#include <cmath>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <iterator>
#include <sstream>

#include "live_position.h"
#include "local_file.h"
#include "site_commands.h"
#include "text.h"

namespace {

struct Options {
    uint32_t seed = 0;
    std::string numbers, particles, dump;  // names of files, or empty
};

bool read_options(const std::vector<std::string>& texts, Options& options) {
    for (size_t i = 0; i < texts.size(); i += 2) {
        const std::string value = i + 1 < texts.size() ? texts[i + 1] : "";
        if (texts[i] == "--seed") {
            if (!read_number(value, options.seed)) return false;
            continue;
        }
        std::string* const file = texts[i] == "--numbers"     ? &options.numbers
                                  : texts[i] == "--particles" ? &options.particles
                                  : texts[i] == "--dump"      ? &options.dump
                                                              : nullptr;
        if (file == nullptr || value.empty()) return false;
        *file = value;
    }
    return true;
}

// The numbers of a file, one after the other.
class GivenNumbers : public RandomNumbers {
public:
    explicit GivenNumbers(const std::vector<char>& bytes) : numbers_(bytes.size() / sizeof(float)) {
        if (!numbers_.empty()) std::memcpy(numbers_.data(), bytes.data(), numbers_.size() * sizeof(float));
    }

    float uniform() override {
        const float number = next();
        if (number >= 0 && number < 1) return number;
        if (problem_.empty()) problem_ = "a random number that should be uniform is not between 0 and 1";
        return 0;
    }
    float normal() override { return next(); }

    const std::string& problem() const { return problem_; }

private:
    float next() {
        if (used_ < numbers_.size()) return numbers_[used_++];
        if (problem_.empty()) problem_ = "there are too few random numbers";
        return 0;
    }

    std::vector<float> numbers_;
    size_t used_ = 0;
    std::string problem_;
};

bool read_file(const std::string& path, std::vector<char>& bytes) {
    std::ifstream file(path, std::ios::binary);
    if (!file) return false;
    bytes.assign(std::istreambuf_iterator<char>(file), {});
    return true;
}

bool read_update(const std::string& line, MeanRssi& rssi) {
    std::istringstream text(line);
    std::string word, more;
    for (std::optional<float>& one : rssi) {
        if (!(text >> word)) return false;
        if (word == "-") continue;
        size_t used = 0;
        try {
            one = std::stof(word, &used);
        } catch (const std::exception&) {
            return false;
        }
        if (used != word.size() || !std::isfinite(*one)) return false;
    }
    return !(text >> more);
}

}  // namespace

int show_positions(const std::string& path, const std::vector<std::string>& texts) {
    Options options;
    if (!read_options(texts, options)) return refuse("wrong option of position");
    LocalFile file(path);
    if (!file.is_open()) return refuse("the file of the map cannot be read");
    std::vector<float> memory(LARGEST_MAP_MEMORY / sizeof(float));
    Map map;
    const std::string problem = read_map(file, std::nullopt, memory.data(), LARGEST_MAP_MEMORY, map);
    if (!problem.empty()) return refuse(problem);

    std::vector<char> bytes;
    if (!options.numbers.empty() && !read_file(options.numbers, bytes)) return refuse("no file of random numbers");
    GivenNumbers given(bytes);
    RandomGenerator own(options.seed);
    RandomNumbers& random = options.numbers.empty() ? static_cast<RandomNumbers&>(own) : given;

    uint32_t count = map.header.particles;
    std::optional<LivePosition> live;
    if (options.particles.empty()) {
        live.emplace(map, random);
    } else {
        if (!read_file(options.particles, bytes) || bytes.empty() || bytes.size() % sizeof(Particle) != 0 ||
            bytes.size() / sizeof(Particle) > MOST_PARTICLES) {
            return refuse("the file of the particles must hold 1 to 10000, of 64 bytes each");
        }
        count = bytes.size() / sizeof(Particle);
        std::memcpy(map.rest, bytes.data(), bytes.size());
        live.emplace(map, random, count);
    }

    std::string shown, line;
    while (std::getline(std::cin, line)) {
        MeanRssi rssi;
        if (!read_update(line, rssi)) return refuse("wrong update " + line);
        const Position position = live->update(rssi);
        char text[128];
        std::snprintf(text, sizeof text, "%.5f %.5f %u\n", position.x, position.y, position.heard);
        shown += position.is_known ? text : "none " + std::to_string(position.heard) + "\n";
    }
    if (!given.problem().empty()) return refuse(given.problem());
    std::cout << shown;
    if (options.dump.empty()) return 0;
    std::ofstream dump(options.dump, std::ios::binary);
    dump.write(reinterpret_cast<const char*>(live->particles()), count * sizeof(Particle));
    dump.close();
    return dump ? 0 : refuse("the file for the particles cannot be written");
}
