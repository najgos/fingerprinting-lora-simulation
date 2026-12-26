// The trial program "buttons-trial": the three buttons and the battery voltage alone. It needs the XIAO ESP32S3, the
// buttons and the divider of the battery; the green light is on the radio board. What it says is in buttons_trial.h,
// and it says that at the serial port of the USB cable.
#include <Arduino.h>

#include "board/trial_program.h"
#include "buttons_trial.h"

namespace {

TrialProgram<ButtonsTrial> program;

}  // namespace

void setup() {
    program.start("buttons", FILES_PRIORITY, FILES_CORE);
}

void loop() {
    vTaskDelete(nullptr);  // the trial has tasks of its own
}
