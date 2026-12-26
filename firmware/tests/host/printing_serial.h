// The serial port of a played board: prints what the device answers.
#pragma once

#include "played_board.h"
#include "serial_files.h"

class PrintingSerial : public SerialPort {
public:
    explicit PrintingSerial(PlayedBoard& board) : board_(board) {}
    void send(const std::string& bytes) override {
        board_.say("serial", reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size());
    }

private:
    PlayedBoard& board_;
};
