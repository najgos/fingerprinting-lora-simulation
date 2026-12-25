#include "scan_player.h"

#include <algorithm>
#include <iostream>
#include <sstream>

#include "site_commands.h"
#include "text.h"

namespace {

bool is_frame(const std::string& word) {
    return word == "frame" || word == "damaged";
}

bool read_milliseconds(const std::string& text, int64_t& microseconds) {
    uint32_t number;
    if (!read_number(text, number)) return false;
    microseconds = int64_t{number} * 1000;
    return true;
}

}  // namespace

std::string ScanPlayer::read(const std::vector<std::string>& options, std::istream& events) {
    for (size_t i = 0; i < options.size(); i += 2) {
        const std::string value = i + 1 < options.size() ? options[i + 1] : "";
        double ppm = 0;
        const bool good = (options[i] == "--ppm" && read_ppm(value, ppm)) ||
                          (options[i] == "--erase" && read_milliseconds(value, erase_us_)) ||
                          (options[i] == "--program" && read_milliseconds(value, program_us_));
        if (!good) return "wrong option of scan";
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
        ended = ended || event.word == "finish" || event.word == "off";
    }
    return "";
}

bool ScanPlayer::read_event(const std::string& line, Event& event) {
    std::istringstream text(line);
    std::string more;
    if (!(text >> event.time >> event.word) || event.time < 0) return false;
    if (is_frame(event.word)) {
        std::string bytes;
        int rssi, snr;
        if (!(text >> bytes >> rssi >> snr) || rssi < 0 || rssi > 255 || snr < -128 || snr > 127) return false;
        event.signal = {static_cast<uint8_t>(rssi), static_cast<int8_t>(snr)};
        if (!read_bytes(bytes, event.bytes)) return false;
    } else if (event.word == "skip") {
        if (!(text >> more) || (more != "direction" && more != "node")) return false;
        event.word += " " + more;
    } else if (event.word == "repeat") {
        uint32_t direction;
        if (!(text >> event.measurement.node >> direction)) return false;
        event.measurement.direction = std::min(direction, 255u);
    } else if (event.word != "start" && event.word != "finish" && event.word != "off" && event.word != "break") {
        return false;
    }
    return !(text >> more);
}

// The chip stands still during the operation. The radio notes the time of a frame that ends meanwhile, but keeps only
// the last one.
void ScanPlayer::before(FlashOperation operation) {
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

int ScanPlayer::play(Store& store, const std::string& name) {
    std::unique_ptr<OpenFile> file;
    if (store.open(name, file) != Status::ok) return refuse("there is no file with this name");
    Plan plan;
    const std::string problem = read_plan(*file, plan);
    if (!problem.empty()) return refuse(problem);
    file.reset();

    CycleClock cycles(plan.period_ms, 0);
    Scan scan(store, plan, cycles, *this);
    while (!scan.is_ready()) scan.run(clock_.shown_at(now_));  // reading takes no time here
    for (;;) {
        for (; next_ < events_.size() && events_[next_].time <= now_; next_++) {
            happens(scan, events_[next_]);
            if (events_[next_].word == "finish") return 0;
        }
        const int64_t wake = scan.wake_at();
        if (wake <= clock_.shown_at(now_)) {
            scan.run(clock_.shown_at(now_));
            continue;
        }
        if (next_ == events_.size()) return 0;
        now_ = events_[next_].time;
        if (wake <= clock_.shown_at(now_)) now_ = clock_.time_of(wake);
    }
}

void ScanPlayer::happens(Scan& scan, const Event& event) {
    if (event.word == "off") flash_.power_off();
    if (event.word == "break") flash_.break_down();
    if (event.word == "start") scan.start();
    if (event.word == "skip direction") scan.skip_direction();
    if (event.word == "skip node") scan.skip_node();
    if (event.word == "repeat") scan.repeat(event.measurement);
    if (event.word == "finish") scan.finish();
    if (is_frame(event.word) && !event.lost) {
        scan.received(clock_.shown_at(event.time), event.bytes.data(), event.bytes.size(), event.word == "frame",
                      event.signal);
    }
}

void ScanPlayer::show(const ScanNews& news) {
    const char* const words[] = {"fits",     "next",    "waiting", "begin",  "again",   "done",
                                 "finished", "skipped", "full",    "failed", "refused", "closed"};
    std::cout << now_ << " " << words[news.kind];
    if (news.kind == ScanNews::fits) {
        std::cout << " " << news.fitting << " of " << news.left;
    } else if ((news.kind >= ScanNews::next && news.kind <= ScanNews::done) || news.kind == ScanNews::skipped) {
        std::cout << " " << news.measurement.node << " " << +news.measurement.direction;
    }
    std::cout << "\n";
}
