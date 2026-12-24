#include "session_player.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <sstream>

#include "disk_session.h"
#include "serial_files.h"

namespace {

class PrintingDriver : public DiskDriver {
public:
    uint32_t now = 0;
    bool new_writes = false;
    bool is_visible() const { return visible_; }
    void say(const char* word) const { std::cout << now << " " << word << std::endl; }

    void show_disk() override {
        visible_ = true;
        say("disk-on");
    }
    void hide_disk() override {
        visible_ = false;
        say("disk-off");
    }
    void hold_writes(bool held) override { held_ = held; }
    bool has_new_writes() override { return new_writes; }
    void leave_bus() override { say("leave-bus"); }
    void join_bus() override { say("join-bus"); }
    void saved(const std::vector<std::string>&) override {
        check_image_is_safe();
        say("saved");
    }
    void failed(Status) override {
        check_image_is_safe();
        say("failed");
    }

private:
    void check_image_is_safe() const {
        if (!visible_ || held_) return;
        std::fprintf(stderr, "the computer could write to the disk while it was taken over\n");
        std::abort();
    }

    bool visible_ = false;
    bool held_ = false;
};

// Prints the kind of each answer.
class PrintingPort : public SerialPort {
public:
    explicit PrintingPort(const PrintingDriver& driver) : driver_(driver) {}
    void send(const std::string& bytes) override {
        line_ += bytes;
        if (bytes != "\n") return;
        std::istringstream words(line_);
        std::string crc, id, word;
        words >> crc >> id >> word;
        driver_.say(("answer-" + word).c_str());
        line_.clear();
    }

private:
    const PrintingDriver& driver_;
    std::string line_;
};

std::vector<uint8_t> read_file(const std::string& path) {
    std::ifstream file(path, std::ios::binary);
    return std::vector<uint8_t>(std::istreambuf_iterator<char>(file), {});
}

bool is_with_file(const std::string& word) {
    return word == "write" || word == "late-write" || word == "serial";
}

bool is_write(const SessionEvent& event) {
    return event.word == "write" || event.word == "late-write";
}

}  // namespace

bool parse_number(const std::string& text, uint32_t& number) {
    if (text.empty() || text.size() > 9 || text.find_first_not_of("0123456789") != std::string::npos) return false;
    number = std::stoul(text);
    return true;
}

bool read_events(std::istream& from, uint32_t disk_size, std::vector<SessionEvent>& events, std::string& error) {
    const std::vector<std::string> words = {"connect", "eject", "suspend", "resume", "measure", "finish", "end"};
    uint32_t last = 0;
    std::string line;
    while (std::getline(from, line)) {
        SessionEvent event;
        const size_t space = std::min(line.find(' '), line.size());
        event.word = line.substr(std::min(space + 1, line.size()));
        const size_t end = event.word.find(' ');
        if (end != std::string::npos && is_with_file(event.word.substr(0, end))) {
            event.file = event.word.substr(end + 1);
            event.word.resize(end);
        } else if (std::find(words.begin(), words.end(), event.word) == words.end()) {
            event.word.clear();
        }
        if (!parse_number(line.substr(0, space), event.time) || event.word.empty() || event.time < last) {
            error = "line " + std::to_string(events.size() + 1) + " is no event, or earlier than the one before";
            return false;
        }
        if (is_write(event) && read_file(event.file).size() != disk_size) {
            error = "line " + std::to_string(events.size() + 1) + ": the image is missing or has a wrong size";
            return false;
        }
        last = event.time;
        events.push_back(event);
        if (event.word == "end") break;
    }
    return true;
}

void play_session(Store& store, uint32_t disk_size, const std::vector<SessionEvent>& events) {
    std::vector<uint8_t> image(disk_size);
    PrintingDriver driver;
    DiskSession session(store, driver, image.data(), image.size());
    PrintingPort port(driver);
    SerialFiles serial(store, port, &session);
    for (const SessionEvent& event : events) {
        for (; driver.now < event.time; driver.now++) session.run(driver.now);
        const uint32_t now = event.time;
        const bool writes = is_write(event) && driver.is_visible();
        const auto write = [&] {
            const std::vector<uint8_t> content = read_file(event.file);
            std::copy_n(content.begin(), std::min(content.size(), image.size()), image.begin());
        };
        if (writes && event.word == "late-write") {
            write();
            driver.new_writes = true;
        }
        session.run(now);  // the timers come before an event at the same moment
        if (event.word == "connect") session.connected(now);
        if (writes) {
            if (event.word == "write" && driver.is_visible()) write();
            driver.new_writes = false;
            session.written(now);
        }
        if (event.word == "serial") {
            const std::vector<uint8_t> bytes = read_file(event.file);
            serial.receive(bytes.data(), bytes.size(), now);
        }
        if (event.word == "eject") session.ejected(now);
        if (event.word == "suspend") session.suspended(now);
        if (event.word == "resume") session.resumed(now);
        if (event.word == "measure" && !session.start_measurement(now)) driver.say("refused");
        if (event.word == "finish") session.finish_measurement(now);
    }
}
