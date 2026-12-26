// The image `receiver`: the device in the hand, with screen and three buttons.
#include <Arduino.h>

#include "board/watchdog.h"
#include "receiver_program.h"

namespace {

Board board;

}  // namespace

void setup() {
    begin_watchdog();
    board.begin();
    start_receiver(board);
}

void loop() {
    vTaskDelete(nullptr);  // the receiver has tasks of its own
}
