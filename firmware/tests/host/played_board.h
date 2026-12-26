// Plays the board: what lies behind its pins, its clock, the time that transfers and the flash take, and everything
// that happens around the device. See `--chips` under "Interface", stage 4, in .autopilot/DECISIONS.md.
#pragma once

#include <deque>
#include <fstream>
#include <istream>
#include <map>
#include <optional>
#include <random>
#include <string>
#include <vector>

#include "device_clock.h"
#include "hardware.h"
#include "light.h"
#include "played_radio.h"
#include "simulated_flash.h"

struct DeviceEvent {
    int64_t time;      // when it is read, that of the world, and in `take` that of the device
    std::string word;  // `frame`, `damaged`, `serial`, or the whole text of any other event
    std::vector<uint8_t> bytes;
    Signal signal{};
};

// Whatever the program calls takes its time, and meanwhile the world goes on. Exists before the flash is mounted.
class PlayedBoard : public Hardware, public FlashTimer {
public:
    explicit PlayedBoard(SimulatedFlash& flash) : flash_(flash) {}

    // All events up to the end of `events`, when the power goes off. The result is what is wrong, or empty.
    std::string read_options(const std::vector<std::string>& options, std::istream& events);

    void power_on(Light& light);                    // what happens at 0 holds from now on
    void set_air(std::optional<RadioSettings> air) { air_ = air; }  // of the stations around: none are there

    bool take(DeviceEvent& event);  // the next one of the USB or the serial port
    bool has_events() const { return !waiting_.empty(); }

    // The program ends as usual then, but nothing gets into the flash any more and nothing is printed.
    bool is_off() const { return is_off_; }

    void say(const std::string& text);  // prints it with the time
    void say(const std::string& word, const uint8_t* bytes, size_t size);

    void before(FlashOperation operation) override;

    void make_output(int pin, bool high) override;
    void make_input(int pin, bool pull_up) override;
    void write(int pin, bool high) override;
    bool read(int pin) override;
    uint32_t millivolts(int pin) override;
    void watch(int pin) override;
    bool take_rise(int64_t& time) override;
    void begin_bus(uint32_t hertz, int sck, int miso, int mosi, int nss) override;
    void transfer(const uint8_t* out, uint8_t* in, uint32_t size) override;
    int64_t now() override { return clock_.shown_at(now_); }
    void wait_until(int64_t time) override;
    void sleep_until(int64_t time) override;
    uint32_t random() override { return random_(); }

private:
    std::string read_event(const std::string& line);
    void go_on_to(int64_t time, bool stops_when_woken = false);
    int64_t next() const;
    void happens(const DeviceEvent& event);
    void switch_off();
    void look_at_dio1();
    void log(const std::string& text);

    SimulatedFlash& flash_;
    std::ofstream log_;
    int64_t erase_us_ = 0, program_us_ = 0;
    std::mt19937 random_{0};

    int64_t now_ = 0;  // in the time of the world
    DeviceClock clock_{0, 1};
    std::vector<DeviceEvent> events_;
    size_t next_event_ = 0;
    std::deque<DeviceEvent> waiting_;  // for the program
    bool is_off_ = false;
    bool stands_still_ = false;  // the chip, during a flash operation
    bool is_woken_ = false;      // something has happened since the last sleep

    std::optional<PlayedRadio> radio_;
    std::optional<RadioSettings> air_;
    std::map<int, bool> outputs_;
    uint32_t hertz_ = 0;
    uint32_t cell_mv_ = 3900;
    bool is_watched_ = false, was_high_ = false;
    std::optional<int64_t> rise_;  // of DIO1, by the clock of the device
    Light* light_ = nullptr;
    int64_t light_at_ = NEVER;
};
