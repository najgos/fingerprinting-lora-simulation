#include "played_board.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <sstream>

#include "device_events.h"
#include "site_commands.h"
#include "text.h"

namespace {

// By the document of the board and not by pins.h, so that a mistake there is noticed.
constexpr int BATTERY = 1, YELLOW_LIGHT = 21, DIO1 = 39, BUSY = 40, RESET = 42, GREEN_LIGHT = 48;

constexpr int64_t READ_US = 1;       // of a pin
constexpr int64_t MEASURE_US = 50;   // of a voltage
constexpr int64_t TRANSFER_US = 4;   // around the bytes of a transfer

const std::string POWER_OFF = "power off";  // nothing that can be read has this name

[[noreturn]] void refuse_pin(const char* reason, int pin) {
    std::fprintf(stderr, "the played board: %s, GPIO%d\n", reason, pin);
    std::abort();
}

std::string hex_text(const uint8_t* bytes, size_t size) {
    const char* const digits = "0123456789abcdef";
    std::string text;
    for (size_t i = 0; i < size; i++) (text += digits[bytes[i] >> 4]) += digits[bytes[i] & 15];
    return text;
}

}  // namespace

// --- options and events ----------------------------------------------------------------------------------------------

std::string PlayedBoard::read_options(const std::vector<std::string>& options, std::istream& events) {
    uint32_t send_delay = 300;
    for (size_t i = 0; i < options.size(); i += 2) {
        const std::string& name = options[i];
        const std::string value = i + 1 < options.size() ? options[i + 1] : "";
        double ppm = 0;
        uint32_t seed = 0;
        if (name == "--chips" && !value.empty()) log_.open(value);
        const bool good = (name == "--chips" && log_.is_open()) || (name == "--ppm" && read_ppm(value, ppm)) ||
                          (name == "--erase" && read_milliseconds(value, erase_us_)) ||
                          (name == "--program" && read_milliseconds(value, program_us_)) ||
                          (name == "--send-delay" && read_number(value, send_delay) && send_delay <= 1000) ||
                          (name == "--seed" && read_number(value, seed));
        if (!good) return "wrong option " + name + " " + value;
        if (name == "--ppm") clock_.speed = 1 + ppm / 1e6;
        if (name == "--seed") random_.seed(seed);
    }
    if (!log_.is_open()) return "--chips is missing";
    radio_.emplace(send_delay, [this](int64_t, const std::vector<uint8_t>& bytes) {
        say("sent", bytes.data(), bytes.size());
    });
    std::string line;
    while (std::getline(events, line)) {
        const std::string problem = read_event(line);
        if (!problem.empty()) return problem;
    }
    events_.push_back({events_.empty() ? 0 : events_.back().time, POWER_OFF, {}});
    return "";
}

std::string PlayedBoard::read_event(const std::string& line) {
    const std::string problem = "wrong event " + line;
    std::istringstream text(line);
    DeviceEvent event{};
    if (!(text >> event.time >> event.word) || event.time < (events_.empty() ? 0 : events_.back().time)) return problem;
    bool good = true;
    if (is_frame(event.word)) {
        good = read_frame_event(text, event.bytes, event.signal);
    } else if (event.word == "serial") {
        std::string bytes, more;
        good = text >> bytes && read_bytes(bytes, event.bytes) && !(text >> more);
    } else {
        std::string rest;  // a file on the disk may have several spaces in its name
        std::getline(text, rest);
        event.word += rest.substr(0, rest.find_last_not_of(" \r") + 1);
        uint32_t cell;
        const bool is_battery = event.word.rfind("battery ", 0) == 0 && read_number(event.word.substr(8), cell);
        good = is_battery || event.word == "off" || event.word == "radio off" || event.word == "radio on" ||
               event.word == "radio restart" || read_usb(event.word) || read_disk_change(event.word);
    }
    if (good) events_.push_back(std::move(event));
    return good ? "" : problem;
}

void PlayedBoard::happens(const DeviceEvent& event) {
    if (event.word == POWER_OFF) return switch_off();
    if (event.word == "off") {
        log_.flush();
        flash_.power_off();
    }
    if (is_frame(event.word)) {
        if (air_) radio_->arrive(*air_, event.bytes, event.signal, event.word == "frame", now_);
    } else if (event.word.rfind("radio ", 0) == 0) {
        radio_->power(event.word != "radio off", now_);
    } else if (event.word.rfind("battery ", 0) == 0) {
        read_number(event.word.substr(8), cell_mv_);
    } else {
        waiting_.push_back(event);
        waiting_.back().time = clock_.shown_at(event.time);
        is_woken_ = true;
    }
}

bool PlayedBoard::take(DeviceEvent& event) {
    if (waiting_.empty()) return false;
    event = std::move(waiting_.front());
    waiting_.pop_front();
    return true;
}

// --- time ------------------------------------------------------------------------------------------------------------

void PlayedBoard::power_on(Light& light) {
    light_ = &light;
    light_at_ = int64_t{1000} * Light::STEP_MS;
    radio_->power(true, 0);
    make_output(GREEN_LIGHT, false);
    go_on_to(0);
}

void PlayedBoard::switch_off() {
    is_off_ = is_woken_ = true;
    flash_.break_down();
    light_at_ = NEVER;
    std::cout.flush();
    log_.close();
}

int64_t PlayedBoard::next() const {
    const int64_t event = next_event_ < events_.size() ? events_[next_event_].time : NEVER;
    return std::min({event, radio_->next(), stands_still_ ? NEVER : light_at_});
}

void PlayedBoard::go_on_to(int64_t time, bool stops_when_woken) {
    while (next() <= time && !(stops_when_woken && is_woken_)) {
        now_ = std::max(now_, next());
        if (radio_->next() <= now_) {
            radio_->go_on_to(now_);
        } else if (next_event_ < events_.size() && events_[next_event_].time <= now_) {
            happens(events_[next_event_++]);
        } else {
            write(GREEN_LIGHT, light_->step());
            light_at_ += int64_t{1000} * Light::STEP_MS;
        }
        look_at_dio1();
    }
    if (!(stops_when_woken && is_woken_) && time != NEVER) now_ = std::max(now_, time);
}

void PlayedBoard::wait_until(int64_t time) {
    go_on_to(clock_.time_of(time));
}

void PlayedBoard::sleep_until(int64_t time) {
    if (time > now()) go_on_to(time == NEVER ? NEVER : clock_.time_of(time), true);
    is_woken_ = false;
}

// Nothing of the program runs meanwhile, only interrupts that need no flash: that of DIO1.
void PlayedBoard::before(FlashOperation operation) {
    log_.flush();  // the power may fail in this operation
    stands_still_ = true;
    go_on_to(now_ + (operation == FlashOperation::erase ? erase_us_ : program_us_));
    stands_still_ = false;
}

// --- pins and bus ----------------------------------------------------------------------------------------------------

void PlayedBoard::log(const std::string& text) {
    if (!is_off_) log_ << now_ << " " << text << "\n";
}

void PlayedBoard::say(const std::string& text) {
    if (!is_off_) std::cout << now_ << " " << text << "\n";
}

void PlayedBoard::say(const std::string& word, const uint8_t* bytes, size_t size) {
    say(word + " " + hex_text(bytes, size));
}

void PlayedBoard::make_output(int pin, bool high) {
    if (pin == YELLOW_LIGHT) refuse_pin("never an output", pin);
    outputs_.erase(pin);
    outputs_.emplace(pin, !high);
    write(pin, high);
}

void PlayedBoard::write(int pin, bool high) {
    const auto output = outputs_.find(pin);
    if (output == outputs_.end()) refuse_pin("is no output", pin);
    if (output->second == high) return;
    output->second = high;
    log("pin " + std::to_string(pin) + " " + (high ? "1" : "0"));
    if (pin == RESET) radio_->reset(high, now_);
    look_at_dio1();
}

void PlayedBoard::make_input(int pin, bool pull_up) {
    log("input " + std::to_string(pin) + (pull_up ? " pullup" : " none"));
}

bool PlayedBoard::read(int pin) {
    go_on_to(now_ + READ_US);
    if (pin == BUSY) return radio_->is_busy(now_);
    if (pin == DIO1) return radio_->dio1();
    refuse_pin("nothing to read", pin);
}

uint32_t PlayedBoard::millivolts(int pin) {
    if (pin != BATTERY) refuse_pin("no voltage to measure", pin);
    go_on_to(now_ + MEASURE_US);
    return cell_mv_ / 2;
}

void PlayedBoard::watch(int pin) {
    if (pin != DIO1) refuse_pin("nothing to watch", pin);
    is_watched_ = true;
}

void PlayedBoard::look_at_dio1() {
    const bool is_high = radio_->dio1();
    if (is_high && !was_high_ && is_watched_) {
        rise_ = now();
        is_woken_ = true;
    }
    was_high_ = is_high;
}

bool PlayedBoard::take_rise(int64_t& time) {
    if (!rise_) return false;
    time = *rise_;
    rise_.reset();
    return true;
}

void PlayedBoard::begin_bus(uint32_t hertz, int sck, int miso, int mosi, int nss) {
    hertz_ = hertz;
    std::string text = "bus radio " + std::to_string(hertz) + " 0";
    for (const int pin : {sck, miso, mosi, nss}) text += " " + std::to_string(pin);
    log(text);
}

void PlayedBoard::transfer(const uint8_t* out, uint8_t* in, uint32_t size) {
    go_on_to(now_ + TRANSFER_US + (int64_t{size} * 8'000'000 + hertz_ - 1) / hertz_);
    radio_->transfer(out, in, size, now_);
    log("radio " + hex_text(out, size) + " " + hex_text(in, size));
    look_at_dio1();
}
