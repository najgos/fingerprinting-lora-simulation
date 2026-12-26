#include "station_device.h"

#include <algorithm>

#include "pins.h"

namespace {

// A battery that is weak right after the power-up may only have a dip. So long the station waits for a better value
// before it sends the first frame, and looks so often. It still sends from the 8th cycle on with the shortest period.
constexpr int64_t DIP_US = 1'000'000, DIP_STEP_US = 20'000;

}  // namespace

StationDevice::StationDevice(Hardware& hardware, StationRadio& radio, Store& store, Light& light, DiskDriver& usb,
                             SerialPort& port, uint8_t* disk, uint32_t disk_bytes)
    : hardware_(hardware), radio_(radio), store_(store), light_(light), usb_(usb),
      session_(store, *this, disk, disk_bytes), serial_(store, port, &session_) {}

void StationDevice::happened(UsbEvent::Kind kind, int64_t time) {
    session_.happened(kind, session_time(time));
    show_state();
}

void StationDevice::wrote(const std::string& bytes, int64_t time) {
    serial_.receive(bytes.data(), bytes.size(), session_time(time));
}

int64_t StationDevice::wake_at() const {
    return std::min(measure_at_, ::wake_at(session_, hardware_.now()));
}

void StationDevice::run() {
    const int64_t now = hardware_.now();
    if (now >= measure_at_) measure_battery(now);
    session_.run(session_time(hardware_.now()));
    if (!has_begun_ || store_.changes() != changes_) read_files();
    show_state();
}

// The receiver tells a weak battery only once, so no frame may hold a voltage that is only a dip. As long as the values
// of the power-up can still outweigh the others, the highest one counts: a dip goes only down.
void StationDevice::measure_battery(int64_t now) {
    const uint32_t millivolts = 2 * hardware_.millivolts(pins::BATTERY);
    highest_ = std::max<uint32_t>(highest_, millivolts);
    if (now >= add_at_) {
        add_at_ = now + Battery::EVERY_US;
        battery_.add(millivolts);
    }
    const bool may_be_dip = now < DIP_US && highest_ < WEAK_BATTERY;
    measure_at_ = may_be_dip ? std::min(add_at_, now + DIP_STEP_US) : add_at_;
    if (!may_be_dip) radio_.set_battery(battery_.is_steady() ? battery_.millivolts() : highest_);
}

void StationDevice::read_files() {
    has_begun_ = true;
    changes_ = store_.changes();
    StationFiles files;
    const bool good = read_station_files(store_, files).empty();
    number_ = good ? files.number : 0;
    if (good) radio_.use(files);
    else radio_.stop();
}

void StationDevice::show_state() {
    if (is_saving_ || session_.is_unsaved()) light_.light();
    else if (!has_begun_) return;  // the light stays dark: whether the files are good is not known yet
    else if (number_ == 0 || session_.has_lost_copy() || has_no_disk_ || radio_.does_not_answer()) light_.blink_fast();
    else light_.blink(number_);
}

// --- what the session does -------------------------------------------------------------------------------------------

void StationDevice::show_disk() {
    is_visible_ = true;
    has_no_disk_ = false;
    usb_.show_disk();
}

void StationDevice::hide_disk() {
    usb_.hide_disk();
    is_visible_ = false;
    is_saving_ = true;
    show_state();
}

void StationDevice::hold_writes(bool held) {
    usb_.hold_writes(held);
    is_saving_ = held;
    show_state();
}

void StationDevice::saved(const std::vector<std::string>& kept) {
    if (!is_visible_) is_saving_ = false;
    usb_.saved(kept);
}

void StationDevice::failed(Status status) {
    // While the disk is made there is none, and nothing is being saved.
    if (!is_saving_) has_no_disk_ = true;
    if (!is_visible_) is_saving_ = false;
    usb_.failed(status);
}
