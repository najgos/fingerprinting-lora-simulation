// The real pins, bus and clock behind the thin layer of `hardware.h`.
#pragma once

#include <SPI.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include "hardware.h"

// Its interrupts lie in the internal memory, so they come also while the flash is erased. There is one object, and it
// stays for ever. For the emulator tests/chip/chip_board.h plays what lies behind some of the pins.
class Board : public Hardware {
public:
    void begin();  // in `setup`, before everything else here

    // What such a task does between two pieces of work: it lets others work until `wake`, but at the longest for 10 ms.
    // So it notices by itself what another task or the USB has done, and nobody has to wake it.
    void rest(int64_t wake);

    void make_output(int pin, bool high) override;
    void make_input(int pin, bool pull_up) override;
    void write(int pin, bool high) override;
    bool read(int pin) override;
    uint32_t millivolts(int pin) override;

    void watch(int pin) override;
    bool take_rise(int64_t& time) override;
    virtual void set_radio_task(TaskHandle_t task);  // to be woken by such a rise

    void watch_changes(int pin) override;  // wakes the task that calls this
    bool take_change(PinChange& change) override;

    void begin_bus(uint32_t hertz, int sck, int miso, int mosi, int nss) override;
    void transfer(const uint8_t* out, uint8_t* in, uint32_t size) override;

    int64_t now() override;
    void wait_until(int64_t time) override;
    void sleep_until(int64_t time) override;
    uint32_t random() override;

private:
    SPIClass radio_bus_{FSPI};
    int select_pin_ = -1;
};
