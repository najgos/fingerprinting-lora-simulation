// The trial program "screen-trial": the display alone, with the driver of the receiver. It needs only the XIAO ESP32S3
// and the display. What it shows and says is in screen_trial.h, and it says that at the serial port of the USB cable.
// The display has the pin of UART0, so whatever is written there reaches nobody, as in the receiver.
#include <Arduino.h>

#include "board/trial_program.h"
#include "screen_trial.h"

namespace {

SPIClass bus(HSPI);  // that of the receiver
TrialProgram<ScreenTrial> program;

}  // namespace

void setup() {
    program.start("display", DISPLAY_PRIORITY, FILES_CORE, bus);
}

void loop() {
    vTaskDelete(nullptr);  // the trial has tasks of its own
}
