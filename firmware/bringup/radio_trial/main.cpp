// The trial program "radio-trial": the radio board alone, with the driver of the devices. It needs only the XIAO
// ESP32S3 and the radio board with its antenna. What it does and says is in radio_trial.h, and it says that at the
// serial port of the USB cable.
#include <Arduino.h>

#include <mutex>
#include <optional>

#include "board/board.h"
#include "board/led.h"
#include "board/tasks.h"
#include "board/terminal.h"
#include "board/watchdog.h"
#include "pins.h"
#include "radio_trial.h"

namespace {

Board board;
UsbSerial port;
Led light;
TrialText text(port);
std::mutex lock;  // for the trial
std::optional<RadioTrial> trial;

void run_radio() {
    int64_t wake;
    {
        const std::lock_guard<std::mutex> guard(lock);
        trial->run();
        wake = trial->wake_at();
    }
    board.rest(wake);
}

void obey(const std::string& word) {
    const std::lock_guard<std::mutex> guard(lock);
    trial->obey(word);
}

// Apart from the radio, which must be on time also when the computer does not read.
void run_text() {
    serve_terminal(port, text, obey);
    tell_alive();
    board.rest(NEVER);
}

}  // namespace

void setup() {
    begin_watchdog();
    port.begin();
    light.begin(pins::LIGHT);
    board.begin();
    text.say(board.now(), std::string("start: ") + start_reason());
    trial.emplace(board, light, text);
    board.set_radio_task(start_task("radio", 8192, RADIO_PRIORITY, RADIO_CORE, run_radio));
    start_task("text", 8192, FILES_PRIORITY, FILES_CORE, run_text);
}

void loop() {
    vTaskDelete(nullptr);  // the trial has tasks of its own
}
