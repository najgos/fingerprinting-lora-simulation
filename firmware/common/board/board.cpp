#include "board/board.h"

#include <Arduino.h>
#include <driver/gpio.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <hal/gpio_ll.h>

#include <algorithm>

namespace {

constexpr int64_t TICK_US = 1000 * portTICK_PERIOD_MS;
constexpr int64_t LOOK_US = 10'000;    // so often a task that rests looks what others have done
constexpr uint32_t MEASUREMENTS = 16;  // for one voltage
constexpr size_t MOST_PINS = 3;        // with noted changes: the buttons

// What the interrupts write. It must be in the internal memory, as every variable outside of a function is.
portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
int64_t rise = NEVER;
TaskHandle_t radio_task = nullptr;

struct ChangingPin {
    int pin;
    TaskHandle_t task;
    PinChanges changes;
};
ChangingPin changing[MOST_PINS];
size_t changing_count = 0;

void IRAM_ATTR wake(TaskHandle_t task) {
    if (task == nullptr) return;
    BaseType_t is_first = pdFALSE;
    vTaskNotifyGiveFromISR(task, &is_first);
    if (is_first) portYIELD_FROM_ISR();
}

void IRAM_ATTR note_rise(void*) {
    portENTER_CRITICAL_ISR(&lock);
    rise = esp_timer_get_time();
    portEXIT_CRITICAL_ISR(&lock);
    wake(radio_task);
}

void IRAM_ATTR note_change(void* argument) {
    ChangingPin& changed = *static_cast<ChangingPin*>(argument);
    portENTER_CRITICAL_ISR(&lock);
    changed.changes.add({changed.pin, gpio_ll_get_level(&GPIO, changed.pin) != 0, esp_timer_get_time()});
    portEXIT_CRITICAL_ISR(&lock);
    wake(changed.task);
}

void add_interrupt(int pin, gpio_int_type_t type, gpio_isr_t handler, void* argument) {
    const auto number = static_cast<gpio_num_t>(pin);
    ESP_ERROR_CHECK(gpio_set_intr_type(number, type));
    ESP_ERROR_CHECK(gpio_isr_handler_add(number, handler, argument));
}

}  // namespace

// `attachInterrupt` of the core would install interrupts that wait while the flash is erased.
void Board::begin() {
    ESP_ERROR_CHECK(gpio_install_isr_service(ESP_INTR_FLAG_IRAM));
}

// --- pins ------------------------------------------------------------------------------------------------------------

void Board::make_output(int pin, bool high) {
    gpio_set_level(static_cast<gpio_num_t>(pin), high);  // `digitalWrite` works only when it is an output already
    pinMode(pin, OUTPUT);
}

void Board::make_input(int pin, bool pull_up) {
    pinMode(pin, pull_up ? INPUT_PULLUP : INPUT);
}

void Board::write(int pin, bool high) {
    digitalWrite(pin, high ? HIGH : LOW);
}

bool Board::read(int pin) {
    return gpio_get_level(static_cast<gpio_num_t>(pin)) != 0;
}

uint32_t Board::millivolts(int pin) {
    uint32_t sum = 0;
    for (uint32_t i = 0; i < MEASUREMENTS; i++) sum += analogReadMilliVolts(pin);
    return sum / MEASUREMENTS;
}

// --- interrupts ------------------------------------------------------------------------------------------------------

void Board::watch(int pin) {
    add_interrupt(pin, GPIO_INTR_POSEDGE, note_rise, nullptr);
}

void Board::set_radio_task(TaskHandle_t task) {
    portENTER_CRITICAL(&lock);
    radio_task = task;
    portEXIT_CRITICAL(&lock);
}

bool Board::take_rise(int64_t& time) {
    portENTER_CRITICAL(&lock);
    time = rise;
    rise = NEVER;
    portEXIT_CRITICAL(&lock);
    return time != NEVER;
}

void Board::watch_changes(int pin) {
    configASSERT(changing_count < MOST_PINS);
    ChangingPin& added = changing[changing_count];
    added.pin = pin;
    added.task = xTaskGetCurrentTaskHandle();
    changing_count++;
    add_interrupt(pin, GPIO_INTR_ANYEDGE, note_change, &added);
}

bool Board::take_change(PinChange& change) {
    portENTER_CRITICAL(&lock);
    ChangingPin* oldest = nullptr;
    for (size_t i = 0; i < changing_count; i++) {
        const PinChange* first = changing[i].changes.first();
        if (first == nullptr) continue;
        if (oldest == nullptr || first->time < oldest->changes.first()->time) oldest = &changing[i];
    }
    if (oldest != nullptr) {
        change = *oldest->changes.first();
        oldest->changes.remove_first();
    }
    portEXIT_CRITICAL(&lock);
    return oldest != nullptr;
}

// --- the bus of the radio --------------------------------------------------------------------------------------------

void Board::begin_bus(uint32_t hertz, int sck, int miso, int mosi, int nss) {
    select_pin_ = nss;
    make_output(nss, true);
    // Nothing else is on this bus, so its settings stay. No `beginTransaction`: it would hold a lock for ever, in the
    // name of a task that ends after `setup`.
    radio_bus_.begin(sck, miso, mosi, -1);
    radio_bus_.setFrequency(hertz);
    radio_bus_.setDataMode(SPI_MODE0);
    radio_bus_.setBitOrder(MSBFIRST);
}

void Board::transfer(const uint8_t* out, uint8_t* in, uint32_t size) {
    digitalWrite(select_pin_, LOW);
    radio_bus_.transferBytes(out, in, size);
    digitalWrite(select_pin_, HIGH);
}

// --- time ------------------------------------------------------------------------------------------------------------

int64_t Board::now() {
    return esp_timer_get_time();
}

void Board::wait_until(int64_t time) {
    // Others work meanwhile, except in the last one or two milliseconds.
    const int64_t ticks = (time - now()) / TICK_US - 1;
    if (ticks > 0) vTaskDelay(ticks);
    while (now() < time) {}
}

// The ticks of the clock are too coarse for the radio, so the last part of one is waited for awake.
void Board::sleep_until(int64_t time) {
    for (int64_t start = now(); start < time; start = now()) {
        const TickType_t ticks = std::min<int64_t>((time - start) / TICK_US, 1000);
        if (ulTaskNotifyTake(pdTRUE, ticks) != 0) return;
    }
}

void Board::rest(int64_t wake) {
    if (wake <= now() + LOOK_US) sleep_until(wake);
    else ulTaskNotifyTake(pdTRUE, LOOK_US / TICK_US);
}

uint32_t Board::random() {
    return esp_random();
}
