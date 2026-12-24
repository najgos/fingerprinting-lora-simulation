#include "disk_session.h"

#include "usb_disk.h"

namespace {

constexpr uint32_t SAVE_AFTER_MS = 5000;   // without writing
constexpr uint32_t LEAVE_AFTER_MS = 3000;  // of sleep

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
    } else if (save_waits_ && is_due(save_at_, now)) {
        driver_.hold_writes(true);
        save(false);
        driver_.hold_writes(false);
    }
}

void DiskSession::connected(uint32_t now) {
    run(now);
    wanted_ = true;
    asleep_ = false;
    show_if_possible();
}

void DiskSession::written(uint32_t now) {
    run(now);
    if (!visible_) return;
    asleep_ = false;
    save_waits_ = true;
    save_at_ = now + SAVE_AFTER_MS;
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
    if (!asleep_) leave_at_ = now + LEAVE_AFTER_MS;
    asleep_ = true;
}

void DiskSession::resumed(uint32_t now) {
    run(now);
    asleep_ = false;
    show_if_possible();
}

bool DiskSession::start_measurement(uint32_t now) {
    run(now);
    if (!visible_) measuring_ = true;
    return !visible_;
}

void DiskSession::finish_measurement(uint32_t now) {
    run(now);
    measuring_ = false;
    show_if_possible();
}

void DiskSession::show_if_possible() {
    if (visible_ || !wanted_ || asleep_ || measuring_) return;
    const Status status = make_disk(store_, image_, size_);
    if (status == Status::ok) {
        visible_ = true;
        save_waits_ = false;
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
}

void DiskSession::save(bool deletions) {
    save_waits_ = false;
    std::vector<std::string> kept;
    const Status status = take_over(store_, image_, size_, deletions, kept);
    if (status == Status::ok) {
        driver_.saved(kept);
    } else {
        driver_.failed(status);
    }
}
