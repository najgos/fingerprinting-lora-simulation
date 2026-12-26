// The trial program "radio-trial": the radio board alone, with the driver of the devices. It needs only the XIAO
// ESP32S3 and the radio board with its antenna. What it does and says is in radio_trial.h, and it says that at the
// serial port of the USB cable.
#include <Arduino.h>

#include "board/led.h"
#include "board/trial_program.h"
#include "pins.h"
#include "radio_trial.h"

namespace {

Led light;
TrialProgram<RadioTrial> program;

}  // namespace

void setup() {
    program.start("radio", RADIO_PRIORITY, RADIO_CORE, light);
    light.begin(pins::LIGHT);
}

void loop() {
    vTaskDelete(nullptr);  // the trial has tasks of its own
}
