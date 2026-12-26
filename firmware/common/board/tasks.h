// The tasks of a device.
#pragma once

#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <functional>

// The higher one goes first. Nothing holds up the radio but the flash, which stops the whole chip.
// The task `usbd` of the core has the same priority as the radio and may run on either core: the radio waits for it up to
// 1 ms.
constexpr UBaseType_t RADIO_PRIORITY = configMAX_PRIORITIES - 1;
constexpr UBaseType_t FILES_PRIORITY = 5, DISPLAY_PRIORITY = 3, CALCULATION_PRIORITY = 2;

// The radio and the long calculations have one core, everything else the other one.
constexpr BaseType_t RADIO_CORE = 1, FILES_CORE = 0;

// From now on this task calls `turn` again and again. The watchdog restarts the device when one call does not end.
// `name` must stay.
TaskHandle_t start_task(const char* name, uint32_t stack_bytes, UBaseType_t priority, BaseType_t core,
                        std::function<void()> turn);

// To be called often by the task that must never stand still. Every 5 s it writes a line like this to UART0:
//
//     alive 35 memory 201344 radio 3120 files 9480
//
// The seconds since the first call, the least free internal memory so far, and for each task the bytes of its stack
// that it has never used. firmware/tests/emulator.py reads that. UART0 is free on the pins of a station; in the
// receiver the display has its pin, so nobody sees it there.
void tell_alive();

// Writes this as a line of its own to UART0, at most 124 characters, from any task. It never waits: when there is no
// room yet for the whole line nothing is written, and the result is false.
bool write_line(const char* text);
