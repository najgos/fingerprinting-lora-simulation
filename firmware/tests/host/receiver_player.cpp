#include "receiver_player.h"

#include <sstream>

#include "cycle_clock.h"
#include "site_commands.h"
#include "text.h"

namespace {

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
    std::string line;
    bool ended = false;
    int64_t latest = 0;
    while (std::getline(events, line)) {
        Event event;
        if (!read_event(line, event) || event.time < latest) return "wrong event " + line;
        latest = event.time;
        if (!ended) events_.push_back(event);
        ended = ended || is_last(event.word);
    }
    return "";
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
    for (std::string more; text >> more;) event.word += " " + more;
    return event.word == "off" || event.word == "break" || is_command(event.word);
}

// The chip stands still during the operation. The radio notes the time of a frame that ends meanwhile, but keeps only
// the last one.
void ReceiverPlayer::before(FlashOperation operation) {
    const int64_t end = now_ + (operation == FlashOperation::erase ? erase_us_ : program_us_);
    if (!events_.empty() && events_.back().word == "off" && events_.back().time < end) flash_.power_off();
    Event* kept = nullptr;
    for (; fetched_ < events_.size() && events_[fetched_].time < end; fetched_++) {
        Event& event = events_[fetched_];
        if (event.time <= now_ || !is_frame(event.word)) continue;
        if (kept != nullptr) kept->lost = true;
        kept = &event;
    }
    now_ = end;
}

void ReceiverPlayer::play_events(bool to_the_end) {
    for (;;) {
        while (next_ < events_.size() && events_[next_].time <= now_) happens(events_[next_++]);
        const int64_t wake = wake_at();
        if (wake <= own_time()) {
            run(own_time());
        } else if (next_ < events_.size()) {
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
    const int64_t time = clock_.shown_at(event.time);
    if (!is_frame(event.word)) return press(time, event.word);
    if (!event.lost) received(time, event.bytes, event.word == "frame", event.signal);
}
