#include "chip_board.h"

#include <algorithm>

#include "pins.h"

namespace {

constexpr int64_t SEND_DELAY_US = 300;  // of the radio chip: the station does not know it
constexpr int64_t TRANSFER_US = 4;      // around the bytes of a transfer
constexpr uint32_t CELL_MV = 3900;

bool is_button(int pin) {
    return pin == pins::BUTTON_UP || pin == pins::BUTTON_MIDDLE || pin == pins::BUTTON_DOWN;
}

}  // namespace

ChipBoard::ChipBoard(Air& air, std::function<void(const std::vector<uint8_t>&)> sent)
    : air_(air), radio_(SEND_DELAY_US, [sent = std::move(sent)](int64_t, const std::vector<uint8_t>& bytes) {
          sent(bytes);
      }) {}

void ChipBoard::begin() {
    Board::begin();
    esp_timer_create_args_t options = {};
    options.callback = [](void* argument) {
        ChipBoard& board = *static_cast<ChipBoard*>(argument);
        const std::lock_guard<std::mutex> guard(board.lock_);
        board.go_on();
    };
    options.arg = this;
    options.name = "air";
    ESP_ERROR_CHECK(esp_timer_create(&options, &timer_));
    const std::lock_guard<std::mutex> guard(lock_);
    radio_.power(true, now());
    go_on();
}

// --- the radio chip --------------------------------------------------------------------------------------------------

void ChipBoard::go_on() {
    for (;;) {
        const int64_t next = std::min(radio_.next(), air_.next());
        const int64_t time = now();
        if (next > time) {
            esp_timer_stop(timer_);  // an error when it does not run
            esp_timer_start_once(timer_, next - time);
            return;
        }
        if (radio_.next() == next) radio_.go_on_to(next);
        else air_.send(radio_);
        look_at_dio1(next);
    }
}

// In place of the interrupt.
void ChipBoard::look_at_dio1(int64_t time) {
    const bool is_high = radio_.dio1();
    if (is_high && !was_high_) {
        rise_ = time;
        if (radio_task_ != nullptr) xTaskNotifyGive(radio_task_);
    }
    was_high_ = is_high;
}

void ChipBoard::make_output(int pin, bool high) {
    Board::make_output(pin, high);
    if (pin == pins::RADIO_RESET) write(pin, high);
}

void ChipBoard::write(int pin, bool high) {
    Board::write(pin, high);
    if (pin != pins::RADIO_RESET) return;
    const std::lock_guard<std::mutex> guard(lock_);
    go_on();
    radio_.reset(high, now());
    look_at_dio1(now());
}

bool ChipBoard::read(int pin) {
    if (is_button(pin)) return (low_pins_ >> pin & 1) == 0;
    if (pin != pins::RADIO_BUSY && pin != pins::RADIO_DIO1) return Board::read(pin);
    const std::lock_guard<std::mutex> guard(lock_);
    go_on();
    return pin == pins::RADIO_BUSY ? radio_.is_busy(now()) : radio_.dio1();
}

void ChipBoard::watch(int) {}

bool ChipBoard::take_rise(int64_t& time) {
    const std::lock_guard<std::mutex> guard(lock_);
    go_on();
    if (!rise_) return false;
    time = *rise_;
    rise_.reset();
    return true;
}

void ChipBoard::set_radio_task(TaskHandle_t task) {
    const std::lock_guard<std::mutex> guard(lock_);
    radio_task_ = task;
}

void ChipBoard::begin_bus(uint32_t hertz, int sck, int miso, int mosi, int nss) {
    hertz_ = hertz;
    Board::begin_bus(hertz, sck, miso, mosi, nss);
}

// The emulator needs no time for the bus, and nobody answers there.
void ChipBoard::transfer(const uint8_t* out, uint8_t* in, uint32_t size) {
    const int64_t end = now() + TRANSFER_US + int64_t{size} * 8'000'000 / hertz_;
    Board::transfer(out, in, size);
    while (now() < end) {}
    const std::lock_guard<std::mutex> guard(lock_);
    go_on();
    radio_.transfer(out, in, size, now());
    go_on();  // it may have begun to send
    look_at_dio1(now());
}

// --- buttons and battery ---------------------------------------------------------------------------------------------

void ChipBoard::watch_changes(int) {
    buttons_task_ = xTaskGetCurrentTaskHandle();
}

void ChipBoard::move_button(int pin, bool is_low) {
    portENTER_CRITICAL(&buttons_lock_);
    if (is_low) low_pins_ |= 1u << pin;
    else low_pins_ &= ~(1u << pin);
    if (buttons_task_ != nullptr) changes_.add({pin, !is_low, now()});
    portEXIT_CRITICAL(&buttons_lock_);
    if (buttons_task_ != nullptr) xTaskNotifyGive(buttons_task_);
}

bool ChipBoard::take_change(PinChange& change) {
    portENTER_CRITICAL(&buttons_lock_);
    const PinChange* const first = changes_.first();
    if (first != nullptr) {
        change = *first;
        changes_.remove_first();
    }
    portEXIT_CRITICAL(&buttons_lock_);
    return first != nullptr;
}

uint32_t ChipBoard::millivolts(int) {
    return CELL_MV / 2;
}
