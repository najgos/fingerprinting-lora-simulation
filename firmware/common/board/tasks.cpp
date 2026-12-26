#include "board/tasks.h"

#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <hal/uart_ll.h>

#include <algorithm>
#include <cstdio>
#include <memory>

#include "board/watchdog.h"

namespace {

constexpr int64_t EVERY_US = 5'000'000;
constexpr size_t MOST_TASKS = 4;

struct Task {
    const char* name;
    std::function<void()> turn;
    TaskHandle_t handle;
};
Task tasks[MOST_TASKS];
size_t count = 0;

void go_on(void* argument) {
    const Task& task = *static_cast<Task*>(argument);
    watch_this_task();
    for (;;) {
        task.turn();
        still_alive();
    }
}

constexpr size_t UART_BYTES = 128;  // so much UART0 can hold until it is sent
portMUX_TYPE uart_lock = portMUX_INITIALIZER_UNLOCKED;

}  // namespace

TaskHandle_t start_task(const char* name, uint32_t stack_bytes, UBaseType_t priority, BaseType_t core,
                        std::function<void()> turn) {
    configASSERT(count < MOST_TASKS);
    Task& task = tasks[count];
    task = {name, std::move(turn), nullptr};
    const auto created = xTaskCreatePinnedToCore(go_on, name, stack_bytes, &task, priority, &task.handle, core);
    configASSERT(created == pdPASS);
    count++;
    return task.handle;
}

bool write_line(const char* text) {
    char line[UART_BYTES + 1];  // it begins with a line end too: the core also writes there
    const uint32_t size = std::min<size_t>(snprintf(line, sizeof line, "\r\n%s\r\n", text), UART_BYTES);
    uart_dev_t* const uart = UART_LL_GET_HW(0);
    portENTER_CRITICAL(&uart_lock);
    const bool has_room = uart_ll_get_txfifo_len(uart) >= size;
    if (has_room) uart_ll_write_txfifo(uart, reinterpret_cast<const uint8_t*>(line), size);
    portEXIT_CRITICAL(&uart_lock);
    return has_room;
}

void tell_alive() {
    static int64_t begin = esp_timer_get_time(), next = begin;
    const int64_t now = esp_timer_get_time();
    if (now < next) return;
    next = now + EVERY_US;
    char line[UART_BYTES];
    const uint32_t memory = heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    int size = snprintf(line, sizeof line, "alive %d memory %lu", static_cast<int>((now - begin) / 1'000'000), memory);
    for (size_t i = 0; i < count; i++) {
        size += snprintf(line + size, sizeof line - size, " %s %u", tasks[i].name,
                         static_cast<unsigned>(uxTaskGetStackHighWaterMark(tasks[i].handle)));
    }
    write_line(line);
}
