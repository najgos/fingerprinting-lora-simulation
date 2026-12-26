#include "board/terminal.h"

#include <Arduino.h>
#include <esp_system.h>

const char* start_reason() {
    switch (esp_reset_reason()) {
        case ESP_RST_POWERON: return "the power came on";
        case ESP_RST_EXT:
        case ESP_RST_USB: return "a reset";
        case ESP_RST_SW: return "the program restarted itself";
        case ESP_RST_BROWNOUT: return "THE VOLTAGE WAS TOO LOW";
        case ESP_RST_PANIC: return "A FAULT IN THE PROGRAM";
        case ESP_RST_INT_WDT:
        case ESP_RST_TASK_WDT:
        case ESP_RST_WDT: return "THE PROGRAM HUNG";
        default: return "another one";
    }
}

void serve_terminal(UsbSerial& port, TrialText& text, const TrialText::Obey& obey,
                    const std::function<void(const char* data, uint32_t size)>& others) {
    static bool was_open = false;
    const bool is_open = Serial;
    if (is_open && !was_open) text.send_all();
    else text.send_new();
    was_open = is_open;
    static char data[1024];
    while (const uint32_t size = port.receive(data, sizeof data)) {
        if (others) others(data, size);
        text.receive(data, size, obey);
    }
}
