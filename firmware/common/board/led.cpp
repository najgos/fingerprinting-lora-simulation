#include "board/led.h"

#include <Arduino.h>
#include <esp_timer.h>

namespace {

constexpr uint32_t STEP_MS = 100;
constexpr int BLINK_STEPS = 4;  // half of them lit
constexpr int PAUSE_STEPS = 12;

}  // namespace

void Led::begin(int pin) {
    pin_ = pin;
    pinMode(pin, OUTPUT);
    esp_timer_create_args_t options = {};
    options.callback = [](void* led) { static_cast<Led*>(led)->step(); };
    options.arg = this;
    options.name = "led";
    esp_timer_handle_t timer;
    if (esp_timer_create(&options, &timer) == ESP_OK) esp_timer_start_periodic(timer, STEP_MS * 1000);
}

void Led::step() {
    const int pattern = pattern_;
    const int blinking = pattern * BLINK_STEPS;
    steps_++;
    bool lit = pattern == 0;
    if (pattern == FAST) lit = steps_ % 2 == 0;
    if (pattern > 0) {
        const int at = steps_ % (blinking + PAUSE_STEPS);
        lit = at < blinking && at % BLINK_STEPS < BLINK_STEPS / 2;
    }
    digitalWrite(pin_, lit ? HIGH : LOW);
}
