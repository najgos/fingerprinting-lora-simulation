// The image `transmitter`: a station, the same for all four. Its number and its site are in the files `station.txt` and
// `plan.csv`, which a computer copies to its USB disk.
#include <Arduino.h>

#include "board/watchdog.h"
#include "transmitter_program.h"

namespace {

Board board;

}  // namespace

void setup() {
    begin_watchdog();
    board.begin();
    start_transmitter(board);
}

void loop() {
    vTaskDelete(nullptr);  // the station has tasks of its own
}
