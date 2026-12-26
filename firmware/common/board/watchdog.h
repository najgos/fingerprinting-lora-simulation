// The watchdog of the chip: it restarts the device when one of its tasks hangs. What is recorded is in the flash then.
#pragma once

#include <cstdint>

// Each operation of the flash gives a sign too, so work on many files may take longer than this.
constexpr uint32_t HANGS_AFTER_MS = 30'000;

void begin_watchdog();  // first of all in `setup`
void watch_this_task();

// The sign of a task that is watched, of any other one it is nothing.
void still_alive();
