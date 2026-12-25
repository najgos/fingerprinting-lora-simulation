#include "receiver_player.h"

#include <algorithm>
#include <optional>
#include <sstream>

#include "cycle_clock.h"
#include "site_commands.h"
#include "text.h"

namespace {

const std::string POWER_OFF = "power off";  // nothing that can be read has this name

bool is_frame(const std::string& word) {
    return word == "frame" || word == "damaged";
}

}  // namespace

bool read_milliseconds(const std::string& text, int64_t& microseconds) {
    uint32_t number;
    if (!read_number(text, number)) return false;
    microseconds = int64_t{number} * 1000;
    return true;
}

std::string ReceiverPlayer::read(const std::vector<std::string>& options, std::istream& events) {
    for (size_t i = 0; i < options.size(); i += 2) {
        const std::string value = i + 1 < options.size() ? options[i + 1] : "";
        double ppm = 0;
        const bool good = (options[i] == "--ppm" && read_ppm(value, ppm)) ||
                          (options[i] == "--erase" && read_milliseconds(value, erase_us_)) ||
                          (options[i] == "--program" && read_milliseconds(value, program_us_)) ||
                          read_option(options[i], value);
        if (!good) return "wrong option of " + name_;
        if (options[i] == "--ppm") clock_.speed = 1 + ppm / 1e6;
    }
    input_ = &events;
    if (is_live_) return "";
    size_t counting = SIZE_MAX;
    while (read_line()) {
        if (counting == SIZE_MAX && is_last(events_.back().word)) counting = events_.size();
    }
    events_.resize(std::min(counting, events_.size()));
    return problem_;
}

bool ReceiverPlayer::read_line() {
    std::string line;
    if (!std::getline(*input_, line)) return false;
    Event event;
    if (!read_event(line, event) || event.time < latest_) {
        problem_ = "wrong event " + line;
        return false;
    }
    latest_ = event.time;
    events_.push_back(event);
    return true;
}

// After the last event the power goes off at the same moment.
bool ReceiverPlayer::read_live() {
    if (!is_live_ || (!events_.empty() && events_.back().word == POWER_OFF)) return false;
    if (!read_line()) events_.push_back({latest_, POWER_OFF, {}});
    return true;
}

void ReceiverPlayer::stop(const std::string& problem) {
    is_stopped_ = true;
    problem_ = problem;
}

// The program ends as usual, but nothing gets into the flash any more.
void ReceiverPlayer::switch_off() {
    is_off_ = true;
    flash_.break_down();
}

bool ReceiverPlayer::read_event(const std::string& line, Event& event) const {
    std::istringstream text(line);
    if (!(text >> event.time >> event.word) || event.time < 0) return false;
    if (is_frame(event.word)) {
        std::string bytes, more;
        int rssi, snr;
        if (!(text >> bytes >> rssi >> snr) || rssi < 0 || rssi > 255 || snr < -128 || snr > 127) return false;
        event.signal = {static_cast<uint8_t>(rssi), static_cast<int8_t>(snr)};
        return read_bytes(bytes, event.bytes) && !(text >> more);
    }
    std::string rest;  // a file on the disk may have several spaces in its name
    std::getline(text, rest);
    event.word += rest.substr(0, rest.find_last_not_of(" \r") + 1);
    return event.word == "off" || event.word == "break" || is_command(event.word);
}

// The chip stands still during the operation. The radio notes the time of a frame that ends meanwhile, but keeps only
// the last one.
void ReceiverPlayer::before(FlashOperation operation) {
    const int64_t end = now_ + (operation == FlashOperation::erase ? erase_us_ : program_us_);
    std::optional<size_t> kept;
    for (fetched_ = std::max(fetched_, next_);; fetched_++) {
        if (fetched_ == events_.size() && (latest_ >= end || !read_live())) break;
        Event& event = events_[fetched_];
        if (event.time >= end) break;
        if (event.word == "off") flash_.power_off();
        if (event.word == POWER_OFF) switch_off();
        if (is_question(event.word) && !event.is_done) {
            answer(event.time, event.word);
            event.is_done = true;
        }
        if (event.time <= now_ || !is_frame(event.word)) continue;
        if (kept) events_[*kept].is_done = true;
        kept = fetched_;
    }
    now_ = end;
}

void ReceiverPlayer::play_events(bool to_the_end) {
    for (;;) {
        while (next_ < events_.size() && events_[next_].time <= now_) {
            const Event event = events_[next_++];  // a copy: more may be read meanwhile
            if (event.word == POWER_OFF) return switch_off();
            happens(event);
            if (is_stopped_) return;
        }
        const int64_t wake = wake_at();
        if (wake <= own_time()) {
            run(own_time());
        } else if (next_ < events_.size() || read_live()) {
            now_ = events_[next_].time;
            if (wake <= own_time()) now_ = clock_.time_of(wake);
        } else if (to_the_end && wake != NEVER) {
            now_ = clock_.time_of(wake);
        } else {
            return;
        }
    }
}

void ReceiverPlayer::happens(const Event& event) {
    if (event.word == "off") flash_.power_off();
    if (event.word == "break") return flash_.break_down();
    if (event.is_done) return;
    if (is_question(event.word)) return answer(event.time, event.word);
    const int64_t time = clock_.shown_at(event.time);
    if (!is_frame(event.word)) press(time, event.word);
    else received(time, event.bytes, event.word == "frame", event.signal);
}
