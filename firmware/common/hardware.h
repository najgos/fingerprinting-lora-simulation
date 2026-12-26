// The thin layer between the code of the stations and the receiver and the board: pins, bus, clock. On the computer
// tests/host/played_board.* takes the place of the board, so all other code runs there as on the board.
#pragma once

#include <cstdint>

#include "pin_changes.h"
#include "times.h"

// Every time is in microseconds since power-up, by the clock of the device.
class Hardware {
public:
    virtual ~Hardware() = default;

    virtual void make_output(int pin, bool high) = 0;  // the pin has this level from the beginning
    virtual void make_input(int pin, bool pull_up) = 0;
    virtual void write(int pin, bool high) = 0;
    virtual bool read(int pin) = 0;
    virtual uint32_t millivolts(int pin) = 0;  // the mean of several measurements

    // From now on an interrupt notes when this pin rises, also while the flash is erased. There is one such pin.
    virtual void watch(int pin) = 0;
    virtual bool take_rise(int64_t& time) = 0;  // the latest one; false when there was none since the last call

    // The same for every change of such a pin, of which there may be several. The oldest one is taken first. When too
    // many wait, some in between are lost, but never the last one of a pin.
    virtual void watch_changes(int pin) = 0;
    virtual bool take_change(PinChange& change) = 0;

    // The bus of the radio, SPI mode 0. One transfer is from pulling `nss` low to letting it go.
    virtual void begin_bus(uint32_t hertz, int sck, int miso, int mosi, int nss) = 0;
    virtual void transfer(const uint8_t* out, uint8_t* in, uint32_t size) = 0;

    virtual int64_t now() = 0;
    virtual void wait_until(int64_t time) = 0;  // to the microsecond, by asking the clock again and again at the end

    // Lets others work until then, or until something happens: a watched pin does what is noted, or an event of the
    // USB comes. With NEVER only until something happens. The board waits awake for the last one or two milliseconds,
    // so in a shorter sleep nobody else works.
    virtual void sleep_until(int64_t time) = 0;

    virtual uint32_t random() = 0;  // all 32 bits
};
