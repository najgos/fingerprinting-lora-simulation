#include "station_radio.h"

#include <algorithm>

namespace {

// Longer than the flash of the board usually takes (45 ms, and 0.6 ms for each 256 bytes), and shorter than the pause
// of a station with the shortest period of the program, 207 ms.
constexpr int64_t ERASE_US = 90'000;
constexpr int64_t PROGRAM_US = 20'000;

bool is_same(const StationFiles& a, const StationFiles& b) {
    return a.number == b.number && a.plan.site == b.plan.site && a.plan.period_ms == b.plan.period_ms &&
           a.plan.radio == b.plan.radio;
}

}  // namespace

void StationRadio::use(const StationFiles& files) {
    const std::lock_guard<std::mutex> guard(lock_);
    if (files_ && is_same(*files_, files)) return;
    files_ = files;
    station_.reset();
    radio_.use(files.plan.radio);
}

void StationRadio::stop() {
    const std::lock_guard<std::mutex> guard(lock_);
    files_.reset();
    station_.reset();
    radio_.stop();
}

void StationRadio::set_battery(uint16_t millivolts) {
    const std::lock_guard<std::mutex> guard(lock_);
    battery_ = millivolts;
}

bool StationRadio::does_not_answer() const {
    const std::lock_guard<std::mutex> guard(lock_);
    return radio_.does_not_answer();
}

uint32_t StationRadio::turns() const {
    const std::lock_guard<std::mutex> guard(lock_);
    return turns_;
}

void StationRadio::run() {
    const std::lock_guard<std::mutex> guard(lock_);
    ReceivedFrame frame;
    while (radio_.take(frame)) {
        if (station_) station_->received(frame.end, frame.bytes, frame.size, frame.intact);
    }
    if (!radio_.is_listening()) return;
    if (!station_ || starts_ != radio_.starts()) {
        starts_ = radio_.starts();
        station_.emplace(*files_, hardware_.now(), hardware_.random());
    }
    if (hardware_.now() < station_->wake_at()) return;
    Transmission transmission;
    const bool sends = station_->run(hardware_.now(), hardware_.random(), battery_.value_or(0), transmission);
    if (sends && battery_) radio_.send(transmission.start, transmission.bytes.data(), transmission.bytes.size());
    turns_++;
}

int64_t StationRadio::wake_at() const {
    const std::lock_guard<std::mutex> guard(lock_);
    return next();
}

int64_t StationRadio::next() const {
    const bool can_send = station_ && radio_.is_listening();
    return can_send ? std::min(station_->wake_at(), radio_.wake_at()) : radio_.wake_at();
}

bool StationRadio::has_pause(int64_t length, uint32_t turns) const {
    const std::lock_guard<std::mutex> guard(lock_);
    if (turns != turns_ && !radio_.is_sending()) return true;
    const int64_t wake = next();
    return wake == NEVER || wake - hardware_.now() >= length;
}

void PatientFlash::wait_for_pause(int64_t length) {
    const uint32_t turns = radio_.turns();
    for (radio_.run(); !radio_.has_pause(length, turns); radio_.run()) hardware_.sleep_until(radio_.wake_at());
}

bool PatientFlash::program(uint32_t address, const void* data, uint32_t size) {
    wait_for_pause(PROGRAM_US);
    return flash_.program(address, data, size);
}

bool PatientFlash::erase(uint32_t address) {
    wait_for_pause(ERASE_US);
    return flash_.erase(address);
}
