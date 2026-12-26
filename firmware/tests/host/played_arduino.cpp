#include "played_arduino.h"

#include <Arduino.h>
#include <SPI.h>

#include <stdexcept>

namespace {

constexpr int DC = 5;  // by the document of the board

PlayedBoard* board;
bool is_data = false;
std::vector<uint8_t> bytes;  // on their way to the display, all with the same level of DC

void send() {
    if (!bytes.empty()) board->send_to_screen(is_data, bytes);
    bytes.clear();
}

}  // namespace

SPIClass SPI;

void play_arduino_on(PlayedBoard& played) {
    board = &played;
}

void pinMode(int pin, int mode) {
    if (mode == OUTPUT) board->make_output(pin, false);
    else board->make_input(pin, false);
}

void digitalWrite(int pin, int level) {
    if (pin == DC) {
        if (is_data == (level == HIGH)) return;
        send();
        is_data = level == HIGH;
    } else {
        board->write(pin, level == HIGH);
    }
}

int digitalRead(int pin) {
    return board->read(pin);
}

void delay(uint32_t milliseconds) {
    board->wait_until(board->now() + int64_t{1000} * milliseconds);
}

bool SPIClass::begin(int8_t sck, int8_t, int8_t mosi, int8_t) {
    sck_ = sck;
    mosi_ = mosi;
    return true;
}

void SPIClass::beginTransaction(const SPISettings& settings) {
    if (is_taken_) throw std::logic_error("on the board this waits for ever: a transaction has not ended");
    is_taken_ = true;
    board->use_screen_bus(settings.hertz, settings.mode, sck_, mosi_);
}

void SPIClass::endTransaction() {
    send();
    is_taken_ = false;
}

uint8_t SPIClass::transfer(uint8_t byte) {
    bytes.push_back(byte);
    return 0;
}
