// Plays the board: what lies behind its pins, its clock, the time that transfers and the flash take, and everything
// that happens around the device. See `--chips` under "Interface", stage 4, in firmware/docs/decisions.md.
#pragma once

#include <deque>
#include <fstream>
#include <functional>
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

    // The device is a receiver in the hand of a person: there are events of the buttons, and questions, which `answer`
    // gets at once. An event is read only when everything before it is done, so that whoever sends them can look at the
    // answers in between. What is wrong with one of them is known later: see `problem`.
    void expect_person(std::function<void(const DeviceEvent&)> answer) { answer_ = std::move(answer); }

    // The device runs a trial program: it has neither files nor a disk, and `off` is the usual end.
    void expect_trial() { is_trial_ = true; }

    // All events up to the end of `events`, when the power goes off. The result is what is wrong, or empty.
    std::string read_options(const std::vector<std::string>& options, std::istream& events);

    void power_on(Light* light = nullptr);          // what happens at 0 holds from now on
    void set_air(std::optional<RadioSettings> air) { air_ = air; }  // of the stations around: none are there

    bool take(DeviceEvent& event);  // the next one of the USB or the serial port
    bool has_events() const { return !waiting_.empty(); }
    // What another task does while the program sleeps, piece by piece. The result is whether there is more to do.
    void meanwhile(std::function<bool()> others) { others_ = std::move(others); }

    void stop(const std::string& problem);  // like the end of the events
    const std::string& problem() const { return problem_; }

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
    void watch_changes(int pin) override;
    bool take_change(PinChange& change) override;
    void begin_bus(uint32_t hertz, int sck, int miso, int mosi, int nss) override;
    void transfer(const uint8_t* out, uint8_t* in, uint32_t size) override;
    void use_screen_bus(uint32_t hertz, int mode, int scl, int sda);
    void send_to_screen(bool is_data, const std::vector<uint8_t>& bytes);
    const int64_t& world_time() const { return now_; }
    const DeviceClock& clock() const { return clock_; }  // of the device

    int64_t now() override { return clock_.shown_at(now_); }
    void wait_until(int64_t time) override;
    void sleep_until(int64_t time) override;
    uint32_t random() override { return random_(); }

private:
    std::string read_event(const std::string& line);
    bool is_for_person(const std::string& event) const;
    void read_next();
    void press(int pin, bool is_low);
    void go_on_to(int64_t time, bool stops_when_woken = false);
    int64_t next();
    void happens(const DeviceEvent& event);
    void switch_off();
    bool dio1() const { return is_dio1_whole_ && radio_->dio1(); }
    void look_at_dio1();
    void log(const std::string& text);

    SimulatedFlash& flash_;
    std::ofstream log_;
    int64_t erase_us_ = 0, program_us_ = 0, read_us_ = 0;
    std::mt19937 random_{0};

    int64_t now_ = 0;  // in the time of the world
    DeviceClock clock_{0, 1};
    std::istream* input_ = nullptr;
    std::function<void(const DeviceEvent&)> answer_;  // empty for a station
    std::function<bool()> others_;
    bool is_trial_ = false;
    std::string problem_;
    int64_t latest_ = 0;              // the time of the last event read
    std::deque<DeviceEvent> events_;  // still to come
    std::deque<DeviceEvent> waiting_;  // for the program
    bool is_off_ = false;
    bool stands_still_ = false;  // the chip, during a flash operation
    bool is_woken_ = false;      // something has happened since the last sleep

    std::optional<PlayedRadio> radio_;
    std::optional<RadioSettings> air_;
    std::map<int, bool> outputs_;
    struct ButtonPin {
        bool is_high = true, is_input = false, is_watched = false;
    };
    std::map<int, ButtonPin> buttons_;
    std::map<int, PinChanges> changes_;  // of the watched ones
    uint32_t hertz_ = 0;
    std::string screen_bus_;
    uint32_t screen_hertz_ = 0;
    uint32_t cell_mv_ = 3900;
    bool is_dio1_whole_ = true;  // its wire
    bool is_watched_ = false, was_high_ = false;
    std::optional<int64_t> rise_;  // of DIO1, by the clock of the device
    Light* light_ = nullptr;
    int64_t light_at_ = NEVER;
};
