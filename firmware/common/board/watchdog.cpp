#include "board/watchdog.h"

#include <esp_task_wdt.h>

void begin_watchdog() {
    esp_task_wdt_config_t options = {};
    options.timeout_ms = HANGS_AFTER_MS;
    options.trigger_panic = true;  // which restarts the chip
    // The idle task is no longer watched: a long import keeps it waiting. While it is being taken off the list it may
    // still give its sign once, and ESP-IDF then writes `task not found` to UART0. That means nothing.
    ESP_ERROR_CHECK(esp_task_wdt_reconfigure(&options));  // the core has started it
}

void watch_this_task() {
    ESP_ERROR_CHECK(esp_task_wdt_add(nullptr));
}

void still_alive() {
    if (esp_task_wdt_status(nullptr) == ESP_OK) esp_task_wdt_reset();
}
