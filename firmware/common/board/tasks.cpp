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

// Never waits: the rest of a text for which there is no room is lost.
void write_to_uart(const char* text, size_t size) {
    uart_dev_t* const uart = UART_LL_GET_HW(0);
    const uint32_t room = uart_ll_get_txfifo_len(uart);
    uart_ll_write_txfifo(uart, reinterpret_cast<const uint8_t*>(text), std::min<uint32_t>(size, room));
}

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

void tell_alive() {
    static int64_t begin = esp_timer_get_time(), next = begin;
    const int64_t now = esp_timer_get_time();
    if (now < next) return;
    next = now + EVERY_US;
    char line[128];  // as much as UART0 can hold
    const uint32_t memory = heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    int size = snprintf(line, sizeof line, "\r\nalive %d memory %lu",
                        static_cast<int>((now - begin) / 1'000'000), memory);
    for (size_t i = 0; i < count; i++) {
        size += snprintf(line + size, sizeof line - size, " %s %u", tasks[i].name,
                         static_cast<unsigned>(uxTaskGetStackHighWaterMark(tasks[i].handle)));
    }
    size += snprintf(line + size, sizeof line - size, "\r\n");
    write_to_uart(line, std::min<size_t>(size, sizeof line - 1));
}
