#include "station_device.h"

#include <algorithm>

#include "pins.h"

StationDevice::StationDevice(Hardware& hardware, StationRadio& radio, Store& store, Light& light, DiskDriver& usb,
                             SerialPort& port, uint8_t* disk, uint32_t disk_bytes)
    : hardware_(hardware), radio_(radio), store_(store), light_(light), usb_(usb),
      session_(store, *this, disk, disk_bytes), serial_(store, port, &session_) {}

void StationDevice::happened(UsbEvent::Kind kind, int64_t time) {
    if (kind == UsbEvent::ejected || kind == UsbEvent::written) is_used_ = true;
    session_.happened(kind, session_time(time));
    show_state();
}

void StationDevice::receive(const void* data, uint32_t size) {
    const uint32_t changes = store_.changes();
    serial_.receive(data, size, session_time(hardware_.now()));
    if (store_.changes() != changes) has_lost_copy_ = false;  // the person has found another way
}

int64_t StationDevice::wake_at() const {
    return std::min(measure_at_, ::wake_at(session_, hardware_.now()));
}

void StationDevice::run() {
    if (hardware_.now() >= measure_at_) {
        measure_at_ = hardware_.now() + Battery::EVERY_US;
        battery_.add(2 * hardware_.millivolts(pins::BATTERY));
        radio_.set_battery(battery_.millivolts());
    }
    session_.run(session_time(hardware_.now()));
    if (!has_begun_ || store_.changes() != changes_) read_files();
    show_state();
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
    else if (number_ == 0 || has_lost_copy_ || has_no_disk_ || radio_.does_not_answer()) light_.blink_fast();
    else light_.blink(number_);
}

// --- what the session does -------------------------------------------------------------------------------------------

void StationDevice::show_disk() {
    is_visible_ = true;
    is_used_ = false;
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
    if (is_used_) has_lost_copy_ = false;  // a sleeping computer lets an untouched disk go too
    usb_.saved(kept);
}

void StationDevice::failed(Status status) {
    // While the disk is made there is none, and nothing is being saved.
    if (is_saving_) has_lost_copy_ = true;
    else has_no_disk_ = true;
    if (!is_visible_) is_saving_ = false;
    usb_.failed(status);
}
