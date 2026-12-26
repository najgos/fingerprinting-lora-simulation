#include "receiver_device.h"

#include <algorithm>

#include "pins.h"

namespace {

constexpr int BUTTON_PINS[BUTTONS] = {pins::BUTTON_UP, pins::BUTTON_MIDDLE, pins::BUTTON_DOWN};  // as in `Button`

Button button_at(int pin) {
    const auto place = std::find(std::begin(BUTTON_PINS), std::end(BUTTON_PINS), pin);
    return static_cast<Button>(place - std::begin(BUTTON_PINS));
}

}  // namespace

ReceiverDevice::ReceiverDevice(Hardware& hardware, ScreenPainter& painter, const ReceiverFlash& flash, Store& store,
                               PositionTask& task, DiskDriver& usb, SerialPort& port, const ReceiverMemory& memory,
                               uint32_t seed)
    : hardware_(hardware), painter_(painter), flash_(flash), radio_(hardware),
      receiver_(store, painter, task, usb, port, memory, seed) {}

void ReceiverDevice::happened(UsbEvent::Kind kind, int64_t time) {
    events_.emplace(time, [this, kind](int64_t at) { receiver_.happened(kind, at); });
}

void ReceiverDevice::wrote(const std::string& bytes, int64_t time) {
    events_.emplace(time, [this, bytes](int64_t at) { receiver_.wrote(bytes, at); });
}

void ReceiverDevice::calculated(const Position& position, int64_t time) {
    events_.emplace(time, [this, position](int64_t at) { receiver_.calculated(position, at); });
}

int64_t ReceiverDevice::wake_at() const {
    const int64_t event = events_.empty() ? NEVER : events_.begin()->first;
    return std::min({measure_at_, event, receiver_.wake_at()});
}

void ReceiverDevice::run() {
    if (!has_begun_) begin();
    const int64_t now = hardware_.now();
    if (now >= measure_at_) measure_battery(now);
    radio_.run();  // every frame that has ended by now
    watch_radio();
    collect();
    go_on_to(now);
    collect();  // or what has woken the task while it waited for the display or the flash would lie there unseen
}

// A button that is held already is no press.
void ReceiverDevice::begin() {
    has_begun_ = true;
    for (const int pin : BUTTON_PINS) {
        hardware_.make_input(pin, true);
        hardware_.watch_changes(pin);
        if (hardware_.read(pin)) continue;
        events_.emplace(0, [this, button = button_at(pin)](int64_t at) { receiver_.changed(button, true, at); });
    }
    measure_battery(hardware_.now());
    receiver_.begin(battery_.millivolts());
}

void ReceiverDevice::measure_battery(int64_t now) {
    measure_at_ = now + Battery::EVERY_US;
    if (!battery_.add(2 * hardware_.millivolts(pins::BATTERY))) return;
    const uint16_t millivolts = battery_.millivolts();
    const bool is_sure = battery_.is_steady();
    events_.emplace(now, [this, millivolts, is_sure](int64_t at) {
        receiver_.measured_battery(millivolts, is_sure, at);
    });
}

void ReceiverDevice::watch_radio() {
    const bool answers = !radio_.does_not_answer();
    if (answers == radio_answers_) return;
    radio_answers_ = answers;
    events_.emplace(hardware_.now(), [this, answers](int64_t at) { receiver_.radio_changed(answers, at); });
}

void ReceiverDevice::collect() {
    HeardFrame frame;
    while (radio_.take(frame)) {
        events_.emplace(frame.end, [this, frame](int64_t at) {
            receiver_.received(at, frame.bytes, frame.size, frame.intact, frame.signal);
        });
    }
    PinChange change;
    while (hardware_.take_change(change)) {
        const Button button = button_at(change.pin);
        const bool is_low = !change.is_high;
        events_.emplace(change.time, [this, button, is_low](int64_t at) { receiver_.changed(button, is_low, at); });
    }
    ScreenPainter::Appeared screen;
    while (painter_.take_appeared(screen)) {
        const uint32_t number = screen.number;
        events_.emplace(screen.time, [this, number](int64_t at) { receiver_.appeared(number, at); });
    }
}

// What lies behind `now` waits for the next call: something could still come before it.
void ReceiverDevice::go_on_to(int64_t now) {
    for (;;) {
        const int64_t event_at = events_.empty() ? NEVER : events_.begin()->first;
        const int64_t next = std::max(time_, std::min(event_at, receiver_.wake_at()));
        if (next > now) return;
        time_ = next;
        const int64_t busy = flash_.busy();
        if (event_at <= time_) {
            const auto event = events_.extract(events_.begin());
            event.mapped()(event_at);
        } else {
            receiver_.run(time_);
        }
        time_ += flash_.busy() - busy;
        radio_.listen(receiver_.radio());
    }
}
