#include "usb_events.h"

#include <algorithm>

void UsbEvents::set_up(uint32_t now) {
    if (set_up_) return;
    set_up_ = true;
    away_ = false;
    add(UsbEvent::connected, now);
}

void UsbEvents::reset(uint32_t now) {
    sleep(now);
    set_up_ = false;
}

void UsbEvents::sleep(uint32_t now) {
    if (away_) return;
    away_ = true;
    add(UsbEvent::suspended, now);
}

void UsbEvents::wake(uint32_t now) {
    if (!away_ || !set_up_) return;  // after a reset the device is there again only when it is set up
    away_ = false;
    add(UsbEvent::resumed, now);
}

void UsbEvents::write(uint32_t now) {
    if (count_ > 0 && events_[count_ - 1].kind == UsbEvent::written) {
        events_[count_ - 1].time = now;
    } else {
        add(UsbEvent::written, now);
    }
}

void UsbEvents::eject(uint32_t now) {
    add(UsbEvent::ejected, now);
}

bool UsbEvents::take(UsbEvent& event) {
    if (count_ == 0) return false;
    event = events_[0];
    std::copy(events_.begin() + 1, events_.begin() + count_, events_.begin());
    count_--;
    return true;
}

bool UsbEvents::has_writes() const {
    return std::any_of(events_.begin(), events_.begin() + count_,
                       [](const auto& event) { return event.kind == UsbEvent::written; });
}

void UsbEvents::add(UsbEvent::Kind kind, uint32_t now) {
    if (count_ == events_.size()) count_--;  // the newest one tells how things are now
    events_[count_++] = {kind, now};
}
