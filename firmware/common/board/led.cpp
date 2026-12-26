#include "board/led.h"

#include <Arduino.h>
#include <esp_timer.h>

void Led::begin(int pin) {
    pin_ = pin;
    pinMode(pin, OUTPUT);
    esp_timer_create_args_t options = {};
    options.callback = [](void* argument) {
        Led& led = *static_cast<Led*>(argument);
        digitalWrite(led.pin_, led.step() ? HIGH : LOW);
    };
    options.arg = this;
    options.name = "led";
    esp_timer_handle_t timer;
    if (esp_timer_create(&options, &timer) == ESP_OK) esp_timer_start_periodic(timer, STEP_MS * 1000);
}
