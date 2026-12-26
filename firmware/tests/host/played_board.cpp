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

const std::map<std::string, int> BUTTON_PINS = {{"up", 2}, {"middle", 3}, {"down", 4}};

constexpr int64_t READ_US = 1;       // of a pin
constexpr int64_t MEASURE_US = 50;   // of a voltage
constexpr int64_t TRANSFER_US = 4;   // around the bytes of a transfer
constexpr int64_t AWAKE_US = 2000;   // at the end of a sleep

const std::string POWER_OFF = "power off";  // nothing that can be read has this name

[[noreturn]] void refuse_pin(const char* reason, int pin) {
    std::fprintf(stderr, "the played board: %s, GPIO%d\n", reason, pin);
    std::abort();
}

bool read_voltage(const std::string& event, const std::string& word, uint32_t& millivolts) {
    return event.rfind(word, 0) == 0 && read_number(event.substr(word.size()), millivolts);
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
    uint32_t send_delay = 300, late = 0;
    for (size_t i = 0; i < options.size(); i += 2) {
        const std::string& name = options[i];
        const std::string value = i + 1 < options.size() ? options[i + 1] : "";
        double ppm = 0;
        uint32_t seed = 0;
        if (name == "--chips" && !value.empty()) log_.open(value);
        const bool good = (name == "--chips" && log_.is_open()) || (name == "--ppm" && read_ppm(value, ppm)) ||
                          (!is_trial_ && name == "--erase" && read_milliseconds(value, erase_us_)) ||
                          (!is_trial_ && name == "--program" && read_milliseconds(value, program_us_)) ||
                          (!is_trial_ && name == "--read" && read_milliseconds(value, read_us_)) ||
                          (is_trial_ && name == "--late" && read_number(value, late) && late <= 100'000) ||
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
    radio_->set_late(late);
    input_ = &events;
    while (!answer_ && input_ != nullptr) read_next();
    return problem_;
}

// After the last event the power goes off at the same moment.
void PlayedBoard::read_next() {
    std::string line;
    if (!std::getline(*input_, line) || !(problem_ = read_event(line)).empty()) {
        events_.push_back({latest_, POWER_OFF, {}});
        input_ = nullptr;
    }
}

bool PlayedBoard::is_for_person(const std::string& event) const {
    const size_t space = event.find(' ');
    const std::string word = event.substr(0, space), rest = space == std::string::npos ? "" : event.substr(space + 1);
    if ((word == "low" || word == "high") && BUTTON_PINS.count(rest) > 0) return answer_ || is_trial_;
    if (!answer_) return false;
    return event == "look" || event == "break" ||
           (word == "shot" && !rest.empty() && rest.find('/') == std::string::npos);
}

std::string PlayedBoard::read_event(const std::string& line) {
    const std::string problem = "wrong event " + line;
    std::istringstream text(line);
    DeviceEvent event{};
    if (!(text >> event.time >> event.word) || event.time < latest_) return problem;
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
        uint32_t millivolts;
        const bool is_voltage = read_voltage(event.word, "battery ", millivolts) ||
                                read_voltage(event.word, "clock ", millivolts);
        good = is_voltage || event.word == "off" || event.word == "radio off" || event.word == "radio on" ||
               event.word == "radio restart" || event.word == "dio1 off" || event.word == "dio1 on" ||
               (!is_trial_ && (read_usb(event.word) || read_disk_change(event.word))) || is_for_person(event.word);
    }
    if (good) {
        latest_ = event.time;
        events_.push_back(std::move(event));
    }
    return good ? "" : problem;
}

void PlayedBoard::happens(const DeviceEvent& event) {
    uint32_t millivolts;
    if (event.word == POWER_OFF) return switch_off();
    if (event.word == "off") {
        if (is_trial_) return switch_off();
        log_.flush();
        flash_.power_off();
    }
    if (is_frame(event.word)) {
        if (air_) radio_->arrive(*air_, event.bytes, event.signal, event.word == "frame", now_);
    } else if (event.word.rfind("radio ", 0) == 0) {
        radio_->power(event.word != "radio off", now_);
    } else if (event.word.rfind("dio1 ", 0) == 0) {
        is_dio1_whole_ = event.word == "dio1 on";
    } else if (read_voltage(event.word, "clock ", millivolts)) {
        radio_->set_clock_need(millivolts);
    } else if (read_voltage(event.word, "battery ", millivolts)) {
        cell_mv_ = millivolts;
    } else if (event.word == "break") {
        flash_.break_down();
    } else if (event.word.rfind("low ", 0) == 0) {
        press(BUTTON_PINS.at(event.word.substr(4)), true);
    } else if (event.word.rfind("high ", 0) == 0) {
        press(BUTTON_PINS.at(event.word.substr(5)), false);
    } else if (is_for_person(event.word)) {
        answer_(event);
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

void PlayedBoard::power_on(Light* light) {
    radio_->power(true, 0);
    if (light != nullptr) {
        light_ = light;
        light_at_ = int64_t{1000} * Light::STEP_MS;
        make_output(GREEN_LIGHT, false);
    }
    go_on_to(0);
}

void PlayedBoard::stop(const std::string& problem) {
    problem_ = problem;
    switch_off();
}

void PlayedBoard::switch_off() {
    is_off_ = is_woken_ = true;
    flash_.break_down();
    light_at_ = NEVER;
    events_.clear();
    input_ = nullptr;
    std::cout.flush();
    log_.close();
}

int64_t PlayedBoard::next() {
    if (events_.empty() && input_ != nullptr) read_next();
    const int64_t event = events_.empty() ? NEVER : events_.front().time;
    return std::min({event, radio_->next(), stands_still_ ? NEVER : light_at_});
}

void PlayedBoard::go_on_to(int64_t time, bool stops_when_woken) {
    while (next() <= time && !(stops_when_woken && is_woken_)) {
        now_ = std::max(now_, next());
        if (radio_->next() <= now_) {
            radio_->go_on_to(now_);
        } else if (!events_.empty() && events_.front().time <= now_) {
            const DeviceEvent event = std::move(events_.front());
            events_.pop_front();
            happens(event);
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

// The board lets others work only for whole ticks of its clock, and waits awake for the rest: after a short sleep they
// have done nothing.
void PlayedBoard::sleep_until(int64_t time) {
    while (others_ && !is_woken_ && time > now() + AWAKE_US && others_()) {}  // `time` may be NOW
    if (time > now()) go_on_to(time == NEVER ? NEVER : clock_.time_of(time), true);
    is_woken_ = false;
}

// Nothing of the program runs while the flash is written, only interrupts that need no flash: that of DIO1. A read
// stops nothing, but the task that reads has the processor for itself, for all less important ones.
void PlayedBoard::before(FlashOperation operation) {
    if (operation == FlashOperation::read) {
        if (read_us_ > 0) go_on_to(now_ + read_us_);
        return;
    }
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
    for (const auto& button : BUTTON_PINS) {
        if (button.second != pin) continue;
        if (!pull_up) refuse_pin("a button needs a pull-up", pin);
        buttons_[pin].is_input = true;
    }
    log("input " + std::to_string(pin) + (pull_up ? " pullup" : " none"));
}

bool PlayedBoard::read(int pin) {
    go_on_to(now_ + READ_US);
    if (pin == BUSY) return radio_->is_busy(now_);
    if (pin == DIO1) return dio1();
    if (const auto button = buttons_.find(pin); button != buttons_.end() && button->second.is_input) {
        return button->second.is_high;
    }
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
    const bool is_high = dio1();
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

void PlayedBoard::watch_changes(int pin) {
    const auto button = buttons_.find(pin);
    if (button == buttons_.end() || !button->second.is_input) refuse_pin("nothing to watch", pin);
    button->second.is_watched = true;
}

bool PlayedBoard::take_change(PinChange& change) {
    PinChanges* oldest = nullptr;
    for (auto& [pin, changes] : changes_) {
        const PinChange* first = changes.first();
        if (first != nullptr && (oldest == nullptr || first->time < oldest->first()->time)) oldest = &changes;
    }
    if (oldest == nullptr) return false;
    change = *oldest->first();
    oldest->remove_first();
    return true;
}

void PlayedBoard::press(int pin, bool is_low) {
    ButtonPin& button = buttons_[pin];
    if (button.is_high == !is_low) return;
    button.is_high = !is_low;
    if (!button.is_watched) return;
    changes_[pin].add({pin, button.is_high, now()});
    is_woken_ = true;
}

void PlayedBoard::use_screen_bus(uint32_t hertz, int mode, int scl, int sda) {
    std::string text = "bus screen " + std::to_string(hertz) + " " + std::to_string(mode) + " " + std::to_string(scl) +
                       " " + std::to_string(sda);
    screen_hertz_ = hertz;
    if (text != screen_bus_) log(text);
    screen_bus_ = std::move(text);
}

void PlayedBoard::send_to_screen(bool is_data, const std::vector<uint8_t>& bytes) {
    go_on_to(now_ + (int64_t{8'000'000} * bytes.size() + screen_hertz_ - 1) / screen_hertz_);
    log((is_data ? "data " : "command ") + hex_text(bytes.data(), bytes.size()));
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
