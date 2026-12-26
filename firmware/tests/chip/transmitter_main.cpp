// For the emulator: the station as it is, in the company of three played ones. It writes `sent HEX` to UART0 for each
// frame of the station.
#include <Arduino.h>

#include <deque>

#include "../../transmitter/transmitter_program.h"
#include "board/watchdog.h"
#include "chip_board.h"
#include "device_files.h"

namespace {

std::optional<Air> air;
std::optional<ChipBoard> board;

std::mutex lock;
std::deque<std::vector<uint8_t>> sent;  // not written yet

Signal strength(uint8_t, int64_t) {
    return {120, 40};  // -60 dBm, 10 dB
}

void keep(const std::vector<uint8_t>& bytes) {
    const std::lock_guard<std::mutex> guard(lock);
    sent.push_back(bytes);
}

std::string next_line() {
    const std::lock_guard<std::mutex> guard(lock);
    if (sent.empty()) return "";
    std::string line = "sent ";
    char digits[3];
    for (const uint8_t byte : sent.front()) {
        snprintf(digits, sizeof digits, "%02x", byte);
        line += digits;
    }
    sent.pop_front();
    return line;
}

}  // namespace

void setup() {
    begin_watchdog();
    StationFiles files;
    const std::string problem = read_station_files(DeviceFiles().store(), files);
    if (!problem.empty()) give_up(problem);
    air.emplace(files.plan, files.number, strength);
    board.emplace(*air, keep);
    board->begin();
    start_transmitter(*board);
}

void loop() {
    const std::string line = next_line();
    if (line.empty()) vTaskDelay(10);
    else say(line);
}
