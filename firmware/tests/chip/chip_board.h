// The board in the emulator: its tasks, its clock, its flash and its memory are those of the chip, and so are the pins
// and the bus of the display. Played is what lies behind the other pins: the radio chip, the buttons and the battery.
#pragma once

#include <esp_timer.h>

#include <functional>
#include <mutex>
#include <optional>
#include <vector>

#include "../host/played_radio.h"
#include "air.h"
#include "board/board.h"

class ChipBoard : public Board {
public:
    // `sent` gets every frame of the device when its last symbol has left the antenna, from any task. It must not wait.
    ChipBoard(Air& air, std::function<void(const std::vector<uint8_t>&)> sent);

    void begin();  // instead of that of `Board`: the radio chip gets its supply too

    void move_button(int pin, bool is_low);  // from any task

    void make_output(int pin, bool high) override;
    void write(int pin, bool high) override;
    bool read(int pin) override;
    uint32_t millivolts(int pin) override;

    void watch(int pin) override;
    bool take_rise(int64_t& time) override;
    void set_radio_task(TaskHandle_t task) override;

    void watch_changes(int pin) override;
    bool take_change(PinChange& change) override;

    void begin_bus(uint32_t hertz, int sck, int miso, int mosi, int nss) override;
    void transfer(const uint8_t* out, uint8_t* in, uint32_t size) override;

private:
    void go_on();  // up to now, with `lock_`: after each call the played world is as it would be at this moment
    void look_at_dio1(int64_t time);

    std::mutex lock_;  // for the radio chip and the air
    Air& air_;
    PlayedRadio radio_;
    esp_timer_handle_t timer_ = nullptr;  // wakes for the next thing that happens by itself
    bool was_high_ = false;               // DIO1
    std::optional<int64_t> rise_;
    TaskHandle_t radio_task_ = nullptr;
    uint32_t hertz_ = 0;

    portMUX_TYPE buttons_lock_ = portMUX_INITIALIZER_UNLOCKED;
    uint32_t low_pins_ = 0;  // one bit for each
    PinChanges changes_;
    TaskHandle_t buttons_task_ = nullptr;
};
