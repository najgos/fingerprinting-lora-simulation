#include "disk_session.h"

#include "times.h"
#include "usb_disk.h"

namespace {

constexpr uint32_t SAVE_AFTER_MS = 5000;   // without writing
constexpr uint32_t LEAVE_AFTER_MS = 3000;  // of sleep
constexpr uint32_t COPYING_MS = 500;       // so soon after a write the computer is still copying

bool is_due(uint32_t time, uint32_t now) {
    return static_cast<int32_t>(now - time) >= 0;
}

}  // namespace

void DiskSession::run(uint32_t now) {
    if (!visible_) return;
    if (asleep_ && is_due(leave_at_, now)) {
        driver_.leave_bus();
        hide();
        save(false);
        driver_.join_bus();
    } else if (save_waits_ && is_due(last_write_ + SAVE_AFTER_MS, now)) {
        driver_.hold_writes(true);
        // Otherwise the computer has just begun to copy again: `written` comes next and starts the 5 s anew.
        if (!driver_.has_new_writes()) save(false);
        driver_.hold_writes(false);
    }
}

std::optional<uint32_t> DiskSession::wake_at() const {
    if (!visible_ || (!asleep_ && !save_waits_)) return {};
    const uint32_t save_at = last_write_ + SAVE_AFTER_MS;
    if (!asleep_) return save_at;
    return save_waits_ && is_due(save_at, leave_at_) ? save_at : leave_at_;
}

void DiskSession::happened(UsbEvent::Kind kind, uint32_t now) {
    switch (kind) {
        case UsbEvent::connected: return connected(now);
        case UsbEvent::suspended: return suspended(now);
        case UsbEvent::resumed: return resumed(now);
        case UsbEvent::written: return written(now);
        case UsbEvent::ejected: return ejected(now);
    }
}

void DiskSession::connected(uint32_t now) {
    run(now);
    wanted_ = true;
    asleep_ = false;
    show_if_possible();
}

void DiskSession::written(uint32_t now) {
    if (!visible_) return;  // no `run` before: a save that is due would take over the first piece of a new copy
    save_waits_ = true;
    last_write_ = now;
    interrupted_ = asleep_;
    if (asleep_) leave_at_ = now + LEAVE_AFTER_MS;
}

void DiskSession::ejected(uint32_t now) {
    run(now);
    wanted_ = false;
    if (!visible_) return;
    hide();
    save(true);
}

void DiskSession::suspended(uint32_t now) {
    run(now);
    if (asleep_) return;
    asleep_ = true;
    leave_at_ = now + LEAVE_AFTER_MS;
    if (is_copying(now)) interrupted_ = true;
    store_.drop_replacement();  // of the serial fallback, whose computer sleeps or has gone
}

void DiskSession::resumed(uint32_t now) {
    run(now);
    asleep_ = false;
    show_if_possible();
}

bool DiskSession::start_measurement(uint32_t now) {
    run(now);
    if (visible_) return false;
    measuring_ = true;
    store_.drop_replacement();
    return true;
}

void DiskSession::finish_measurement(uint32_t now) {
    run(now);
    measuring_ = false;
    show_if_possible();
}

Status DiskSession::hide_for_serial(uint32_t now) {
    run(now);
    if (!visible_) return Status::ok;
    if (interrupted_ || is_copying(now)) return Status::interrupted;
    hide();
    return save(false);
}

bool DiskSession::is_copying(uint32_t now) const {
    return save_waits_ && now - last_write_ < COPYING_MS;
}

void DiskSession::show_if_possible() {
    if (visible_ || !wanted_ || asleep_ || measuring_) return;
    store_.drop_replacement();
    driver_.making_disk();
    const Status status = make_disk(store_, image_, size_);
    if (status == Status::ok) {
        visible_ = true;
        has_lost_copy_ = has_lost_copy();
        has_failed_ = false;
        save_waits_ = false;
        interrupted_ = false;
        driver_.show_disk();
    } else {
        wanted_ = false;
        driver_.failed(status);
    }
}

void DiskSession::hide() {
    wanted_ = false;
    visible_ = false;
    driver_.hide_disk();
    if (driver_.has_new_writes()) interrupted_ = true;
}

Status DiskSession::save(bool deletions) {
    save_waits_ = false;
    std::vector<std::string> kept;
    const uint32_t changes = store_.changes();
    const Status status = interrupted_ ? Status::interrupted : take_over(store_, image_, size_, deletions, kept);
    has_failed_ = status != Status::ok;
    if (!has_failed_ && (deletions || store_.changes() != changes)) has_lost_copy_ = false;
    if (status == Status::ok) {
        driver_.saved(kept);
    } else {
        driver_.failed(status);
    }
    return status;
}

uint32_t session_time(int64_t now) {
    return static_cast<uint32_t>(now / 1000);
}

int64_t wake_at(const DiskSession& session, int64_t now) {
    const std::optional<uint32_t> wake = session.wake_at();
    if (!wake) return NEVER;
    return (now / 1000 + static_cast<int32_t>(*wake - session_time(now))) * 1000;  // the 32 bits may overflow
}
